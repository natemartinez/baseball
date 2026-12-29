from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.database.db import get_player
from backend.engine.game_engine import GameEngine
from backend.engine.models.baserunner import Baserunner
from backend.engine.models.player import Player


EMPTY_BASES = {'first': None, 'second': None, 'third': None}


def _fresh_game(make_game):
    game = make_game(seed=42, batter_id=4)
    game.bases = dict(EMPTY_BASES)
    game.outs = 0
    game.balls = 0
    game.strikes = 0
    return game


def _snapshot_for(game, *, speed=80.0):
    batter = game.current_batter_obj()
    return Baserunner.from_player(batter, team=game._batting_team_name(), speed=speed)


def _activity(result, snapshot, *, description=None, batted_ball=None):
    return SimpleNamespace(
        pitch_result=result,
        call=result,
        description=description or result,
        is_strike=result in ('CALLED_STRIKE', 'SWINGING_STRIKE'),
        batted_ball=batted_ball,
        batter_runner=snapshot,
        batter_ratings={'speed': snapshot.speed},
    )


def test_batter_runner_snapshot_uses_activity_ratings_and_enforces_team(make_game):
    game = make_game(seed=42, batter_id=4)
    batter = game.current_batter_obj()
    activity = SimpleNamespace(
        batter_runner=None,
        batter_ratings={'speed': 84.5},
    )
    snapshot = game._batter_runner_snapshot(activity, batter, 'Away')
    assert isinstance(snapshot, Baserunner)
    assert snapshot is not batter
    assert snapshot.id == batter.id
    assert snapshot.name == batter.name
    assert snapshot.team == 'Away'
    assert snapshot.speed == 84.5

    existing = Baserunner.from_player(batter, team='Other', speed=77.0)
    activity_with_snapshot = SimpleNamespace(
        batter_runner=existing,
        batter_ratings={'speed': 12.0},
    )
    normalized = game._batter_runner_snapshot(activity_with_snapshot, batter, 'Away')
    assert normalized is not existing
    assert normalized.team == 'Away'
    assert normalized.speed == 77.0
    assert existing.team == 'Other'


def test_batter_runner_snapshot_ignores_magicmock_runner_and_ratings(make_game):
    game = make_game(seed=42, batter_id=4)
    batter = game.current_batter_obj()
    activity = MagicMock()
    snapshot = game._batter_runner_snapshot(activity, batter, 'Away')
    assert isinstance(snapshot, Baserunner)
    assert snapshot.id == batter.id
    assert snapshot.team == 'Away'


@pytest.mark.parametrize(
    ('result', 'base'),
    [
        ('SINGLE', 'first'),
        ('DOUBLE', 'second'),
        ('TRIPLE', 'third'),
        ('ERROR', 'first'),
        ('FIELDERS_CHOICE', 'first'),
    ],
)
def test_batter_snapshot_is_placed_on_awarded_base(make_game, result, base):
    game = _fresh_game(make_game)
    batter = game.current_batter_obj()
    snapshot = _snapshot_for(game, speed=88.0)
    game._apply_batter_activity(_activity(result, snapshot), batter)

    assert isinstance(game.bases[base], Baserunner)
    assert game.bases[base] is snapshot
    assert game.bases[base].speed == 88.0
    for other_base in ('first', 'second', 'third'):
        if other_base != base:
            assert game.bases[other_base] is None
    assert isinstance(game.current_batter_obj(), Player)
    assert game.current_batter_obj() is batter


def test_walk_uses_same_batter_snapshot_and_places_at_first(make_game):
    game = _fresh_game(make_game)
    game.balls = 3
    batter = game.current_batter_obj()
    snapshot = _snapshot_for(game, speed=91.0)
    activity = _activity('BALL', snapshot)
    activity.batter_runner = None
    activity.batter_ratings = {'speed': 91.0}

    diff = game._apply_batter_activity(activity, batter)

    assert diff.advance_batter is True
    assert game.bases['first'] is not None
    assert isinstance(game.bases['first'], Baserunner)
    assert game.bases['first'].speed == 91.0
    assert game.bases['first'].team == game._batting_team_name()
    assert game.bases['first'].id == batter.id
    assert game.bases['second'] is None
    assert game.bases['third'] is None


def test_home_run_scores_batter_snapshot_without_putting_on_base(make_game):
    game = _fresh_game(make_game)
    batter = game.current_batter_obj()
    snapshot = _snapshot_for(game, speed=75.0)
    before_score = dict(game.score)

    diff = game._apply_batter_activity(_activity('HOME_RUN', snapshot), batter)

    assert game.bases == EMPTY_BASES
    assert snapshot not in game.bases.values()
    assert diff.score_delta.get('Away', 0) == 1
    assert game.score['Away'] == before_score['Away'] + 1
    assert game._stats_tracker.get_line(snapshot)['home_runs'] == 1


@pytest.mark.parametrize(
    'result',
    ['CALLED_STRIKE', 'SWINGING_STRIKE', 'IN_PLAY_OUT', 'BALL', 'FOUL'],
)
def test_non_runner_outcomes_do_not_place_batter_snapshot_on_base(make_game, result):
    game = _fresh_game(make_game)
    if result == 'BALL':
        game.balls = 0
    if result in ('CALLED_STRIKE', 'SWINGING_STRIKE'):
        game.strikes = 2
    batter = game.current_batter_obj()
    snapshot = _snapshot_for(game, speed=80.0)

    game._apply_batter_activity(_activity(result, snapshot), batter)

    for base in ('first', 'second', 'third'):
        assert game.bases[base] is None
    if result in ('CALLED_STRIKE', 'SWINGING_STRIKE', 'IN_PLAY_OUT'):
        assert game.outs == 1
    if result in ('CALLED_STRIKE', 'SWINGING_STRIKE'):
        assert game._stats_tracker.get_line(snapshot)['at_bats'] == 1


def test_double_play_records_batter_out_and_does_not_place_snapshot(make_game):
    game = _fresh_game(make_game)
    game.bases = {
        'first': Baserunner.from_dict({'id': 9, 'name': 'Existing', 'speed': 50}),
        'second': None,
        'third': None,
    }
    batter = game.current_batter_obj()
    snapshot = _snapshot_for(game, speed=80.0)

    game._apply_batter_activity(_activity('DOUBLE_PLAY', snapshot), batter)

    assert game.outs == 2
    assert game.bases['first'] is None
    assert snapshot not in game.bases.values()
    assert snapshot.id != (game.bases['first'].id if game.bases['first'] else None)


def test_transition_does_not_mutate_lineup_player_and_payload_serializes(make_game):
    game = _fresh_game(make_game)
    batter = game.current_batter_obj()
    original_ratings = dict(batter.ratings)
    original_name = batter.name
    snapshot = _snapshot_for(game, speed=86.0)

    game._apply_batter_activity(_activity('SINGLE', snapshot), batter)

    assert batter.name == original_name
    assert dict(batter.ratings) == original_ratings
    assert game.current_batter_obj() is batter
    payload = game.get_game_state_payload()
    base_payload = payload['bases']['first']
    assert isinstance(base_payload, dict)
    assert base_payload['name'] == snapshot.name
    assert base_payload['speed'] == 86.0
    assert not isinstance(base_payload, Baserunner)


def test_practice_mode_discards_pending_runner_decision():
    pitcher = get_player(1)
    batter = get_player(2)
    home = {
        'name': 'Home',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    away = {
        'name': 'Away',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    game = GameEngine(home, away, 'Home', 'Away', seed=2)
    game.set_baserunning_control('away', 'MANUAL')
    game.bases = {'first': None, 'second': None, 'third': {'id': 2, 'name': 'Smith', 'speed': 70}}

    thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    rx = thrown['execution']['realized_x']
    rz = thrown['execution']['realized_z']
    awaiting = game.resolve_pitch(
        batter_decision='SWING',
        swing_input={
            'aim_x': rx,
            'aim_y': rz - 0.08,
            'timing_offset_ms': 45.0,
            'charge': 0.3,
        },
    )
    assert awaiting['phase'] == 'AWAITING_RUNNER_DECISIONS'
    assert game.has_pending_runner_decision is True

    game.mode_controller.set_mode('practice')
    assert game.has_pending_runner_decision is False
    assert game.pitch_phase == 'IDLE'
