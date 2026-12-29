"""Hybrid server/client caching contract tests for the play API."""

import copy
import json

from backend.api.app import create_app
from backend.api.play_cache import PlayCache, apply_state_patch, make_state_patch
from backend.engine.batting_engine.contact import contact_outcome
from backend.engine.game_engine.main import GameEngine
from backend.database.db import get_player


def _headers(session_id):
    return {'X-Session-Id': session_id}


def _start(client, session_id, seed=7):
    res = client.post(
        '/api/start_game',
        json={'home_team_id': 1, 'away_team_id': 2, 'seed': seed},
        headers=_headers(session_id),
    )
    assert res.status_code == 200
    return res.get_json()


def _throw(client, session_id):
    res = client.post(
        '/api/pitch/throw',
        json={
            'selection_mode': 'user',
            'pitch_name': 'Four-Seam Fastball',
            'target_zone': 'heart',
        },
        headers=_headers(session_id),
    )
    assert res.status_code == 200
    return res.get_json()


def _resolve(client, session_id, action_id='act-1', contact=None, extra=None):
    payload = {
        'batter_decision': 'SWING',
        'contact': contact or {
            'contacted': True,
            'exit_velocity_mph': 104.0,
            'launch_angle_deg': 16.0,
            'spray_angle_deg': -15.0,
        },
        'action_id': action_id,
    }
    if extra:
        payload.update(extra)
    return client.post(
        '/api/pitch/resolve',
        json=payload,
        headers=_headers(session_id),
    )


def test_state_revision_and_idempotent_resolve_replay():
    client = create_app().test_client()
    start = _start(client, 'hybrid-idem-1')
    assert start['state_revision'] == 0
    thrown = _throw(client, 'hybrid-idem-1')
    assert thrown['state_revision'] == 1
    assert thrown.get('throw_id')

    first = _resolve(client, 'hybrid-idem-1', action_id='same-action')
    assert first.status_code == 200
    first_body = first.get_json()
    assert first_body['status'] == 'success'
    assert first_body['state_revision'] == 2
    assert first.headers.get('X-State-Revision') == '2'
    assert first_body['state_revision'] == first_body['game_state']['state_revision']

    replay = _resolve(client, 'hybrid-idem-1', action_id='same-action')
    assert replay.status_code == 200
    replay_body = replay.get_json()
    assert replay_body == first_body
    assert replay.headers.get('X-Idempotent-Replay') == 'true'

    state = client.get('/api/state', headers=_headers('hybrid-idem-1')).get_json()
    assert state['state_revision'] == 2
    assert state['game']['state_revision'] == 2


def test_prefer_patch_response_applies_to_client_state_and_revision_mismatch_falls_back():
    client = create_app().test_client()
    start = _start(client, 'hybrid-patch-1')
    _throw(client, 'hybrid-patch-1')
    before_state = client.get('/api/state', headers=_headers('hybrid-patch-1')).get_json()['game']
    rev = before_state['state_revision']
    assert rev == 1

    patched = _resolve(
        client,
        'hybrid-patch-1',
        action_id='patch-action',
        extra={'prefer_patch': True, 'client_state_revision': rev},
    )
    assert patched.status_code == 200
    body = patched.get_json()
    assert body['patch_applied'] is True
    assert 'state_patch' in body
    assert 'game_state' not in body
    assert 'game' not in body
    assert body['base_state_revision'] == rev
    assert body['state_revision'] == rev + 1

    after_state = client.get('/api/state', headers=_headers('hybrid-patch-1')).get_json()['game']
    reconstructed = apply_state_patch(before_state, body['state_patch'])
    assert reconstructed == after_state

    # Wrong client revision returns the full state instead of a patch.
    _start(client, 'hybrid-patch-2')
    _throw(client, 'hybrid-patch-2')
    mismatch = _resolve(
        client,
        'hybrid-patch-2',
        action_id='patch-mismatch',
        extra={'prefer_patch': True, 'client_state_revision': 99},
    )
    mismatch_body = mismatch.get_json()
    assert mismatch_body['patch_applied'] is False
    assert 'game_state' in mismatch_body
    assert 'state_patch' not in mismatch_body


def test_shallow_single_runs_play_simulation_without_outcome_lock():
    class _FixedRng:
        def random(self):
            return 0.99

    result = contact_outcome.resolve_contact_outcome(
        70.0, 24.0, -10.0, rng=_FixedRng()
    )
    assert result is not None
    assert result['call'] == 'SINGLE'
    assert result['batted_ball']['outcome_locked'] is False
    assert result['batted_ball']['resolution_mode'] == 'contested'
    assert isinstance(result['batted_ball']['throws'], list)
    assert len(result['batted_ball']['throws']) >= 1
    assert result['batted_ball']['play_end_time_s'] > result['batted_ball']['hang_time_s']

    contested = contact_outcome.resolve_contact_outcome(
        104.0, 16.0, -15.0, rng=_FixedRng()
    )
    assert contested is not None
    assert contested['call'] in ('DOUBLE', 'TRIPLE')
    assert contested['batted_ball']['outcome_locked'] is False
    assert contested['batted_ball']['resolution_mode'] == 'contested'
    assert contested['batted_ball']['throws']
    assert contested['batted_ball']['play_end_time_s'] > contested['batted_ball']['hang_time_s']


def test_shallow_single_api_returns_compact_patch_metadata():
    client = create_app().test_client()
    _start(client, 'hybrid-locked-1')
    _throw(client, 'hybrid-locked-1')
    before = client.get('/api/state', headers=_headers('hybrid-locked-1')).get_json()['game']
    res = _resolve(
        client,
        'hybrid-locked-1',
        action_id='locked-single',
        contact={
            'contacted': True,
            'exit_velocity_mph': 70.0,
            'launch_angle_deg': 24.0,
            'spray_angle_deg': -10.0,
        },
        extra={'prefer_patch': True, 'client_state_revision': before['state_revision']},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body['status'] == 'success'
    assert body['outcome_locked'] is False
    assert body['resolution_mode'] == 'contested'
    assert body['pitch_details']['outcome_locked'] is False
    assert body['pitch_details']['batted_ball']['outcome_locked'] is False
    assert body['pitch_details']['batted_ball']['throws']
    assert 'state_patch' in body
    assert 'game_state' not in body


def test_play_cache_bounds_ttl_and_state_patch_semantics():
    now = [0.0]
    cache = PlayCache(max_entries=2, ttl_seconds=10.0, clock=lambda: now[0])
    cache.put('a', {'value': 1})
    cache.put('b', {'value': 2})
    cache.put('c', {'value': 3})
    assert len(cache) == 2
    assert cache.get('a') is None
    assert cache.get('b') == {'value': 2}
    now[0] = 11.0
    assert cache.get('b') is None
    assert len(cache) == 0

    old = {'bases': {'first': {'id': 1}, 'second': None}, 'count': 1, 'drop_me': True}
    new = {'bases': {'first': None, 'second': None}, 'count': 2}
    patch = make_state_patch(old, new)
    reconstructed = apply_state_patch(old, patch)
    assert reconstructed == new
    assert reconstructed['bases']['first'] is None
    assert 'drop_me' not in reconstructed
    # Patch inputs are not mutated.
    assert old['bases']['first'] == {'id': 1}
    assert 'drop_me' in old


def test_cpu_single_request_path_returns_revision():
    client = create_app().test_client()
    _start(client, 'hybrid-cpu-1')
    res = client.post('/api/sim_at_bat', headers=_headers('hybrid-cpu-1'))
    assert res.status_code == 200
    body = res.get_json()
    assert body.get('status') == 'success'
    assert 'state_revision' in body
    assert body['state_revision'] >= 1
