"""End-to-end payload, stats, and determinism tests for baserunning/defense."""

from backend.database.db import get_player
from backend.engine.batting_engine.engine import BatterActivity
from backend.engine.game_engine import GameEngine


def _game(seed=7):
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
    return GameEngine(home, away, 'Home', 'Away', seed=seed)


def _activity(result, batted_ball=None):
    return BatterActivity(
        decision='SWING',
        swing_probability=0.9,
        pitch_result=result,
        call=result,
        description=f'{result} test',
        is_in_play=True,
        is_strike=False,
        zone_name='heart',
        zone_category='HEART',
        exit_velocity_mph=95.0,
        launch_angle_deg=12.0,
        spray_angle_deg=0.0,
        contact_quality='SOLID',
        batter_ratings={},
        batted_ball=batted_ball,
    )


def test_game_payload_bases_include_runner_speed_and_box_score_runs():
    game = _game()
    runner_player = game.away_lineup[0]
    runner = {
        'id': runner_player.id,
        'name': runner_player.name,
        'jersey_number': runner_player.number,
        'position': runner_player.position,
        'team': 'Away',
        'speed': 80.0,
    }
    game.bases = {'first': None, 'second': runner, 'third': None}
    game._apply_batter_activity(_activity('DOUBLE'), game.current_batter_obj())

    assert game.score['Away'] == 1
    assert game.bases['second'] is not None
    assert 'speed' in game.bases['second']
    assert game._stats_tracker.get_line(runner)['runs'] == 1

    payload = game.get_game_state_payload()
    assert payload['bases']['second']['speed'] > 0
    away_line = next(
        line for line in payload['box_score']['away']['batters'] if line['id'] == runner_player.id
    )
    assert away_line['runs'] == 1
    batter_line = next(
        line for line in payload['box_score']['away']['batters'] if line['id'] == game.away_lineup[0].id
    )
    assert batter_line['hits'] >= 1


def test_resolved_pitch_payload_includes_throw_and_baserunning_telemetry():
    game = _game(seed=4)
    game.bases = {
        'first': {
            'id': 501,
            'name': 'Fast Runner',
            'jersey_number': 5,
            'position': 'CF',
            'team': 'Away',
            'speed': 85.0,
        },
        'second': None,
        'third': None,
    }
    thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    assert thrown['status'] == 'success'
    res = game.resolve_pitch(
        batter_decision='SWING',
        contact={
            'contacted': True,
            'exit_velocity_mph': 100.0,
            'launch_angle_deg': 38.0,
            'spray_angle_deg': -16.0,
        },
    )
    assert res['status'] == 'success'
    details = res['pitch_details']
    assert details['pitch_result'] == 'TRIPLE'
    trace = details['batted_ball']
    assert trace['throw'] is not None
    assert trace['throw']['target_base'] in ('2B', '3B', 'HOME')
    assert trace['throw']['ball_arrival_time_s'] > 0
    assert 'baserunning' in details
    base = details['baserunning']
    assert base['runs'] >= 1
    assert base['rbi'] >= 1
    assert base['outs_recorded'] == 0
    assert res['gameday_packet']['result'].get('baserunning') is not None
    assert res['game_state']['bases']['third'] is not None
    assert 'speed' in res['game_state']['bases']['third']
    assert res['game_state']['score']['away'] >= 1


def test_seeded_baserunning_and_telemetry_are_deterministic():
    def run():
        game = _game(seed=99)
        game.bases = {
            'first': {'id': 601, 'name': 'Runner', 'jersey_number': 6, 'position': 'CF', 'team': 'Away', 'speed': 86.0},
            'second': None,
            'third': None,
        }
        rows = []
        for ev, la, sp in ((104.0, 16.0, -15.0), (105.0, 22.0, -25.0)):
            if not game.has_pending_pitch:
                thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
                assert thrown['status'] == 'success'
            res = game.resolve_pitch(
                batter_decision='SWING',
                contact={
                    'contacted': True,
                    'exit_velocity_mph': ev,
                    'launch_angle_deg': la,
                    'spray_angle_deg': sp,
                },
            )
            assert res['status'] == 'success'
            rows.append(
                (
                    res['pitch_details']['pitch_result'],
                    res['pitch_details']['description'],
                    tuple(
                        (res['game_state']['bases'][k] or {}).get('name')
                        for k in ('first', 'second', 'third')
                    ),
                    res['game_state']['score']['away'],
                    repr(res['pitch_details'].get('baserunning')),
                )
            )
        return rows

    assert run() == run()
