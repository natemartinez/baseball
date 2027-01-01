import pytest

from backend.api.app import create_app
from backend.database.db import get_player
from backend.engine.game_engine import GameEngine


def _manual_flyout_game(*, mode='MANUAL'):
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
    game.bases = {'first': None, 'second': None, 'third': {'id': 2, 'name': 'Smith', 'speed': 70}}
    game.outs = 0
    game.set_baserunning_control('away', mode)
    return game


def _resolve_flyout(game):
    thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    rx = thrown['execution']['realized_x']
    rz = thrown['execution']['realized_z']
    return game.resolve_pitch(
        batter_decision='SWING',
        swing_input={
            'aim_x': rx,
            'aim_y': rz - 0.08,
            'timing_offset_ms': 45.0,
            'charge': 0.25,
        },
    )


def test_manual_mode_defers_resolution_without_mutating_state():
    game = _manual_flyout_game()
    thrown = game.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    revision_after_throw = game.state_revision
    rx = thrown['execution']['realized_x']
    rz = thrown['execution']['realized_z']
    response = game.resolve_pitch(
        batter_decision='SWING',
        swing_input={
            'aim_x': rx,
            'aim_y': rz - 0.08,
            'timing_offset_ms': 45.0,
            'charge': 0.25,
        },
    )

    assert response['status'] == 'success'
    assert response['phase'] == 'AWAITING_RUNNER_DECISIONS'
    assert response['state_revision'] == revision_after_throw
    assert response['runner_decisions'] == [{
        'decision_id': 'third:HOME:2',
        'runner_id': 2,
        'runner_name': 'Smith',
        'from_base': 'third',
        'target_base': 'HOME',
        'kind': 'TAG_UP',
        'options': ['TAG_UP', 'HOLD'],
        'auto_intent': 'HOLD',
    }]
    assert game.has_pending_runner_decision is True
    assert game.has_pending_pitch is True
    assert game.outs == 0
    assert game.bases['third'] is not None
    assert game.score == {'Away': 0, 'Home': 0}
    assert game.current_at_bat_pitches == []
    assert game.pitch_phase == 'AWAITING_RUNNER_DECISIONS'

    # Other pitch actions are blocked while decisions are pending.
    assert game.resolve_pitch(batter_decision='SWING')['status'] == 'error'
    assert game.throw_pitch(pitch_intent='STRIKE', target_zone='heart')['status'] == 'error'
    with pytest.raises(RuntimeError):
        game.set_baserunning_control('away', 'AUTO')


def test_invalid_decision_is_retryable_then_auto_commits_once():
    game = _manual_flyout_game()
    response = _resolve_flyout(game)
    assert response['phase'] == 'AWAITING_RUNNER_DECISIONS'

    bad = game.resolve_runner_decisions({'bogus:HOME:2': 'ADVANCE'})
    assert bad['status'] == 'error'
    assert bad['code'] == 'INVALID_RUNNER_DECISION'
    assert game.has_pending_runner_decision is True
    assert game.outs == 0

    bad_value = game.resolve_runner_decisions({'third:HOME:2': 'ADVANCE'})
    assert bad_value['status'] == 'error'
    assert bad_value['code'] == 'INVALID_RUNNER_DECISION'
    assert game.has_pending_runner_decision is True

    final = game.resolve_runner_decisions({'third:HOME:2': 'AUTO'})
    assert final['status'] == 'success'
    assert final['phase'] == 'RESOLVED'
    assert game.has_pending_runner_decision is False
    assert game.has_pending_pitch is False
    assert game.outs == 1
    assert game.bases['third'] is not None
    assert game.pitch_phase == 'IDLE'

    late = game.resolve_runner_decisions({'third:HOME:2': 'AUTO'})
    assert late['status'] == 'error'
    assert late['code'] == 'NO_PENDING_RUNNER_DECISION'


def test_manual_tag_up_override_can_lose_race_and_be_thrown_out():
    game = _manual_flyout_game()
    response = _resolve_flyout(game)
    assert response['phase'] == 'AWAITING_RUNNER_DECISIONS'

    final = game.resolve_runner_decisions({'third:HOME:2': 'TAG_UP'})
    assert final['status'] == 'success'
    assert final['phase'] == 'RESOLVED'
    assert game.outs == 2
    assert game.score == {'Away': 0, 'Home': 0}
    assert game.bases['third'] is None


def test_auto_decision_matches_auto_mode_outcome():
    auto_game = _manual_flyout_game(mode='AUTO')
    manual_game = _manual_flyout_game(mode='MANUAL')
    auto_result = _resolve_flyout(auto_game)
    manual_await = _resolve_flyout(manual_game)
    assert manual_await['phase'] == 'AWAITING_RUNNER_DECISIONS'
    manual_result = manual_game.resolve_runner_decisions({})

    assert auto_result['phase'] == 'RESOLVED'
    assert manual_result['phase'] == 'RESOLVED'
    assert auto_game.outs == manual_game.outs
    assert auto_game.score == manual_game.score
    assert {
        base: (runner.id if runner is not None else None)
        for base, runner in auto_game.bases.items()
    } == {
        base: (runner.id if runner is not None else None)
        for base, runner in manual_game.bases.items()
    }


def _headers(session_id):
    return {'X-Session-Id': session_id}


def test_api_baserunning_control_and_staged_runner_resolution():
    app = create_app()
    client = app.test_client()
    session_id = 'baserunner-api-test'
    started = client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': 2},
        headers=_headers(session_id),
    )
    assert started.status_code == 200
    session = app.extensions['session_manager'].peek(session_id)
    engine = session.engine
    engine.bases = {'first': {'id': 2, 'name': 'Speedster', 'speed': 99}, 'second': None, 'third': None}
    engine.outs = 0

    control = client.post(
        '/api/baserunning/control',
        json={'team': 'away', 'mode': 'manual'},
        headers=_headers(session_id),
    )
    assert control.status_code == 200
    control_body = control.get_json()
    assert control_body['game_state']['baserunning_control'] == {'home': 'AUTO', 'away': 'MANUAL'}

    thrown = engine.throw_pitch(pitch_intent='STRIKE', target_zone='heart', practice=True)
    rx = thrown['execution']['realized_x']
    rz = thrown['execution']['realized_z']
    awaiting = engine.resolve_pitch(
        batter_decision='SWING',
        swing_input={
            'aim_x': rx,
            'aim_y': rz - 0.05,
            'timing_offset_ms': 0.0,
            'charge': 0.3,
        },
    )
    assert awaiting['phase'] == 'AWAITING_RUNNER_DECISIONS'
    assert awaiting['runner_decisions'][0]['decision_id'] == 'first:HOME:2'
    assert awaiting['game_state']['outs'] == 0
    assert awaiting['game_state']['bases']['first']['name'] == 'Speedster'

    toggle_pending = client.post(
        '/api/baserunning/control',
        json={'team': 'away', 'mode': 'AUTO'},
        headers=_headers(session_id),
    )
    assert toggle_pending.status_code == 409

    invalid = client.post(
        '/api/pitch/resolve_runners',
        json={'runner_decisions': {'missing:HOME:2': 'ADVANCE'}},
        headers=_headers(session_id),
    )
    assert invalid.status_code == 400
    assert invalid.get_json()['code'] == 'INVALID_RUNNER_DECISION'

    final = client.post(
        '/api/pitch/resolve_runners',
        json={
            'runner_decisions': {'first:HOME:2': 'HOLD'},
            'action_id': 'runner-final-1',
        },
        headers=_headers(session_id),
    )
    assert final.status_code == 200
    final_body = final.get_json()
    assert final_body['phase'] == 'RESOLVED'
    assert final_body['game_state']['outs'] == 0
    assert final_body['game_state']['bases']['third']['name'] == 'Speedster'
    assert final_body['game_state']['bases']['second'] is not None

    replay = client.post(
        '/api/pitch/resolve_runners',
        json={
            'runner_decisions': {'first:HOME:2': 'HOLD'},
            'action_id': 'runner-final-1',
        },
        headers=_headers(session_id),
    )
    assert replay.status_code == 200
    assert replay.headers.get('X-Idempotent-Replay') == 'true'
    assert replay.get_json()['play_id'] == final_body['play_id']

    duplicate = client.post(
        '/api/pitch/resolve_runners',
        json={'runner_decisions': {}},
        headers=_headers(session_id),
    )
    assert duplicate.status_code == 409


def test_api_baserunning_control_validation_and_no_pending_error():
    app = create_app()
    client = app.test_client()
    session_id = 'baserunner-api-validation'
    client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': 3},
        headers=_headers(session_id),
    )
    assert client.post(
        '/api/baserunning/control',
        json={'team': 'home', 'mode': 'INVALID'},
        headers=_headers(session_id),
    ).status_code == 400
    assert client.post(
        '/api/baserunning/control',
        json={'team': 'nobody', 'mode': 'AUTO'},
        headers=_headers(session_id),
    ).status_code == 400
    no_pending = client.post(
        '/api/pitch/resolve_runners',
        json={'runner_decisions': {}},
        headers=_headers(session_id),
    )
    assert no_pending.status_code == 409
    assert no_pending.get_json()['code'] == 'NO_PENDING_RUNNER_DECISION'
