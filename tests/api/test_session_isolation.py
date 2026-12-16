"""Tests verifying Flask-app-scoped per-session game isolation and concurrency safety."""

import pytest

from backend.api.app import create_app


def test_sessions_have_isolated_engines_and_health():
    app = create_app()
    client = app.test_client()

    # Before any game starts, /api/health reports active_game=False per session
    h_a = client.get('/api/health', headers={'X-Session-Id': 'user-a'})
    assert h_a.status_code == 200
    assert h_a.get_json()['active_game'] is False

    # User A starts Yankees (2) at Home vs Mets (1) Away
    start_a = client.post(
        '/api/start_game',
        json={'home_team_id': 2, 'away_team_id': 1, 'seed': 101},
        headers={'X-Session-Id': 'user-a'},
    )
    assert start_a.status_code == 200
    assert start_a.get_json()['home_team'] == 'New York Yankees'

    # Health is now active for user-a, still False for user-b
    assert client.get('/api/health', headers={'X-Session-Id': 'user-a'}).get_json()['active_game'] is True
    assert client.get('/api/health', headers={'X-Session-Id': 'user-b'}).get_json()['active_game'] is False

    # User B starts Mets (1) at Home vs Yankees (2) Away
    start_b = client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': 202},
        headers={'X-Session-Id': 'user-b'},
    )
    assert start_b.status_code == 200
    assert start_b.get_json()['home_team'] == 'New York Mets'

    # User A throws a pitch; User B's pitch count and teams remain untouched
    throw_a = client.post(
        '/api/pitch/throw',
        json={'target_zone': 'heart'},
        headers={'X-Session-Id': 'user-a'},
    )
    assert throw_a.status_code == 200

    state_a = client.get('/api/state', headers={'X-Session-Id': 'user-a'}).get_json()
    state_b = client.get('/api/state', headers={'X-Session-Id': 'user-b'}).get_json()
    assert state_a['game']['home_team'] == 'New York Yankees'
    assert state_b['game']['home_team'] == 'New York Mets'
    assert state_a['game']['current_pitcher']['stats']['pitches_thrown'] == 1
    assert state_b['game']['current_pitcher']['stats']['pitches_thrown'] == 0


def test_lineup_swap_is_isolated_to_session():
    app = create_app()
    client = app.test_client()

    client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': 11},
        headers={'X-Session-Id': 'swap-a'},
    )
    client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': 11},
        headers={'X-Session-Id': 'swap-b'},
    )

    before_b = client.get('/api/state', headers={'X-Session-Id': 'swap-b'}).get_json()
    first_away_b = before_b['lineups'][1]['lineup'][0]['player']['name']
    second_away_b = before_b['lineups'][1]['lineup'][1]['player']['name']
    assert first_away_b != second_away_b

    swap_res = client.post(
        '/api/swap_lineup',
        json={'team': 2, 'pos1': 1, 'pos2': 2},
        headers={'X-Session-Id': 'swap-a'},
    )
    assert swap_res.status_code == 200

    after_a = client.get('/api/state', headers={'X-Session-Id': 'swap-a'}).get_json()
    after_b = client.get('/api/state', headers={'X-Session-Id': 'swap-b'}).get_json()
    assert after_a['lineups'][1]['lineup'][0]['player']['name'] == second_away_b
    assert after_b['lineups'][1]['lineup'][0]['player']['name'] == first_away_b


def test_separate_create_app_instances_do_not_share_sessions():
    app1 = create_app()
    app2 = create_app()
    c1 = app1.test_client()
    c2 = app2.test_client()

    c1.post('/api/start_game', json={'home_team_id': 2, 'away_team_id': 1, 'seed': 7})
    assert c1.get('/api/health').get_json()['active_game'] is True
    assert c2.get('/api/health').get_json()['active_game'] is False


def test_invalid_session_id_rejected():
    app = create_app()
    client = app.test_client()

    for bad_id in ['bad id with spaces', '../escape', 'a' * 65, '   ']:
        res = client.get('/api/state', headers={'X-Session-Id': bad_id})
        assert res.status_code == 400
        assert res.get_json()['status'] == 'error'


def test_lru_eviction_skips_active_requests():
    from backend.api.sessions import SessionManager

    manager = SessionManager(max_sessions=2, ttl_seconds=3600.0)
    with manager.checkout('s1') as s1:
        s1.engine = 'active-s1'
        with manager.checkout('s2') as s2:
            s2.engine = 'idle-s2'
        # Now s1 is still checked out (active_requests=1), s2 is idle.
        # Adding s3 must evict s2 (oldest idle), NOT s1.
        with manager.checkout('s3') as s3:
            s3.engine = 'new-s3'

        assert manager.peek('s1') is not None
        assert manager.peek('s2') is None
        assert manager.peek('s3') is not None


def test_session_manager_env_bounds(monkeypatch):
    monkeypatch.setenv('MAX_SESSIONS', '25')
    monkeypatch.setenv('SESSION_TTL_SECONDS', '90.5')
    app = create_app()
    manager = app.extensions['session_manager']
    assert manager.max_sessions == 25
    assert manager.ttl_seconds == 90.5


def test_session_manager_env_bounds_fall_back_on_invalid_values(monkeypatch):
    monkeypatch.setenv('MAX_SESSIONS', '0')
    monkeypatch.setenv('SESSION_TTL_SECONDS', 'not-a-number')
    app = create_app()
    manager = app.extensions['session_manager']
    assert manager.max_sessions == 500
    assert manager.ttl_seconds == 7200.0
