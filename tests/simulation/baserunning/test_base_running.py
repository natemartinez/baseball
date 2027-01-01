import sys
from pathlib import Path


from backend.database.db import get_player
from backend.engine.game_engine import GameEngine
from backend.engine.game_engine.game_logic.base_running import advance_on_hit, advance_on_walk

BATTER = {'id': 1, 'name': 'Doe', 'jersey_number': 7, 'position': 'RF', 'team': 'Away'}
RUNNER_A = {'id': 2, 'name': 'Smith', 'speed': 70}
RUNNER_B = {'id': 3, 'name': 'Jones'}
RUNNER_C = {'id': 4, 'name': 'Clark'}
EMPTY = {'first': None, 'second': None, 'third': None}


def test_single_empty_bases():
    new_bases, runs = advance_on_hit(EMPTY, 1, BATTER)
    assert runs == 0
    assert new_bases['first'] == BATTER
    assert new_bases['second'] is None


def test_home_run_clears_bases():
    bases = {'first': RUNNER_A, 'second': RUNNER_B, 'third': RUNNER_C}
    new_bases, runs = advance_on_hit(bases, 4, BATTER)
    assert runs == 4
    assert all(v is None for v in new_bases.values())


def test_double_scores_runner_on_second():
    bases = {'first': None, 'second': RUNNER_A, 'third': None}
    new_bases, runs = advance_on_hit(bases, 2, BATTER)
    assert runs == 1
    assert new_bases['second'] == BATTER


def test_does_not_mutate_input():
    bases = {'first': RUNNER_A, 'second': None, 'third': None}
    original = dict(bases)
    advance_on_hit(bases, 1, BATTER)
    assert bases == original


def test_walk_no_runners():
    new_bases, runs = advance_on_walk(EMPTY, BATTER)
    assert runs == 0
    assert new_bases['first'] == BATTER


def test_walk_bases_loaded_scores_run():
    bases = {'first': RUNNER_A, 'second': RUNNER_B, 'third': RUNNER_C}
    new_bases, runs = advance_on_walk(bases, BATTER)
    assert runs == 1
    assert new_bases['first'] == BATTER
    assert new_bases['second'] == RUNNER_A
    assert new_bases['third'] == RUNNER_B


def test_deep_flyout_strong_estimated_arm_holds_runner_at_third():
    """Judgment model: a 277-ft flyout is held when throw time beats tag time."""
    # Arrange: deterministic McLean (P) vs Judge (RF) matchup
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
    game.bases = {'first': None, 'second': None, 'third': dict(RUNNER_A)}
    game.outs = 0

    thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    rx = thrown['execution']['realized_x']
    rz = thrown['execution']['realized_z']

    # Act: ~288 ft outfield flyout
    res = game.resolve_pitch(
        batter_decision='SWING',
        swing_input={'aim_x': rx, 'aim_y': rz - 0.12, 'timing_offset_ms': 45.0, 'charge': 0.25},
    )

    # Assert
    assert res['gameday_packet']['result']['call'] == 'IN_PLAY_OUT'
    assert res['game_state']['outs'] == 1
    assert res['game_state']['bases']['third'] is not None
    assert res['game_state']['score']['away'] == 0

