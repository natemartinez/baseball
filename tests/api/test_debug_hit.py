"""Tests for POST /api/debug/hit pitch-to-barrel forced-contact endpoint."""

import pytest

from backend.api.app import create_app
from backend.database.roster_store import roster_store


@pytest.fixture
def client():
    roster_store.warmup()
    app = create_app()
    app.config['TESTING'] = True
    return app.test_client()


def test_debug_hit_produces_fair_in_play_hit_without_hardcoded_ev_la(client):
    resp = client.post('/api/debug/hit', json={})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['status'] == 'success'
    assert data['call'] in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN', 'IN_PLAY_OUT')

    pitch = data['pitch']
    assert pitch['pitch_name']
    assert pitch['velocity_mph'] > 0.0
    assert pitch['realized_x'] is not None
    assert pitch['realized_z'] is not None

    swing = data['swing']
    assert swing['intended_tier'] in ('BARREL', 'BAD_CONTACT')
    assert swing['contact_tier'] in ('BARREL', 'SOLID', 'WEAK')
    assert swing['aim_x'] is not None
    assert swing['aim_y'] is not None
    assert swing['timing_offset_ms'] is not None

    bb = data['batted_ball']
    assert bb['hang_time_s'] > 0.0
    assert 16 <= len(bb['samples']) <= 48
    assert bb['intercept_point'] is not None
    assert bb['fielder_id'] is not None
    assert bb['fielder_start'] is not None
    assert bb['chase_speed_fps'] > 0.0
    assert isinstance(bb.get('events'), list)
    assert 'backspin_rpm' in bb
    assert 'sidespin_rpm' in bb

    import json
    assert len(json.dumps(bb).encode('utf-8')) < 4096


def test_debug_hit_is_deterministic_with_seed_and_varies_without_seed(client):
    r1 = client.post('/api/debug/hit', json={'seed': 12345}).get_json()
    r2 = client.post('/api/debug/hit', json={'seed': 12345}).get_json()
    assert r1['pitch'] == r2['pitch']
    assert r1['swing'] == r2['swing']
    assert r1['batted_ball'] == r2['batted_ball']

    # Unseeded calls should sample varied pitch/barrel outcomes
    samples = [
        client.post('/api/debug/hit', json={}).get_json()['batted_ball']['spray_angle_deg']
        for _ in range(5)
    ]
    assert len(set(samples)) > 1


def test_debug_hit_does_not_mutate_live_game_state(client):
    before = client.get('/api/state').get_json()['game']
    resp = client.post('/api/debug/hit', json={'seed': 99})
    assert resp.status_code == 200
    after = client.get('/api/state').get_json()['game']

    assert after['balls'] == before['balls']
    assert after['strikes'] == before['strikes']
    assert after['outs'] == before['outs']
    assert after['inning'] == before['inning']
    assert after['score'] == before['score']
    assert after['bases'] == before['bases']


def test_debug_hit_target_xy_solves_ev_and_spray_toward_clicked_spot(client):
    resp = client.post(
        '/api/debug/hit',
        json={
            'target_x_ft': 90.0,
            'target_y_ft': 260.0,
            'launch_angle_deg': 30.0,
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['status'] == 'success'
    swing = data['swing']
    assert 45.0 <= swing['exit_velocity_mph'] <= 122.0
    assert swing['launch_angle_deg'] == 30.0
    assert swing['spray_angle_deg'] > 15.0
    bb = data['batted_ball']
    assert 16 <= len(bb['samples']) <= 48
    assert bb['fielder_id'] is not None


def test_debug_hit_target_xy_clamps_unreachable_distance_to_mlb_ev_bounds(client):
    # 410 ft with a -4 deg grounder exceeds 122 mph physical range -> clamps to 122.0 mph
    resp = client.post(
        '/api/debug/hit',
        json={
            'target_x_ft': 0.0,
            'target_y_ft': 410.0,
            'launch_angle_deg': -4.0,
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['swing']['exit_velocity_mph'] == 122.0


def test_debug_hit_target_xy_respects_explicit_ev_override_capped_at_110(client):
    resp = client.post(
        '/api/debug/hit',
        json={
            'target_x_ft': -40.0,
            'target_y_ft': 110.0,
            'launch_angle_deg': -4.0,
            'exit_velocity_mph': 115.0,
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['swing']['exit_velocity_mph'] == 110.0
    assert data['swing']['launch_angle_deg'] == -4.0


def test_debug_hit_supports_backstop_negative_y_and_catcher_popup(client):
    resp = client.post(
        '/api/debug/hit',
        json={
            'target_x_ft': 0.0,
            'target_y_ft': -20.0,
            'launch_angle_deg': 76.0,
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert abs(data['swing']['spray_angle_deg']) > 150.0
    assert data['batted_ball']['fielder_id'] == 'C'
    assert data['call'] == 'IN_PLAY_OUT'


def test_debug_hit_supports_foul_territory_grounder(client):
    resp = client.post(
        '/api/debug/hit',
        json={
            'target_x_ft': -85.0,
            'target_y_ft': 50.0,
            'launch_angle_deg': -4.0,
            'exit_velocity_mph': 95.0,
        },
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['call'] == 'FOUL'
    assert data['swing']['spray_angle_deg'] < -45.0


def test_debug_hit_high_pop_lands_directly_inside_catcher_zone(client):
    for tx, ty in ((0.0, 15.0), (0.0, -12.0), (-15.0, 20.0)):
        resp = client.post(
            '/api/debug/hit',
            json={
                'target_x_ft': tx,
                'target_y_ft': ty,
                'launch_angle_deg': 72.0,
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()
        bb = data['batted_ball']
        assert bb['fielder_id'] == 'C'
        assert data['call'] == 'IN_PLAY_OUT'
        assert abs(bb['landing_x_ft'] - tx) < 3.0
        assert abs(bb['landing_y_ft'] - ty) < 3.0


def test_debug_hit_includes_active_defense_with_catcher_and_ratings(client):
    for body in ({'seed': 7}, {'target_x_ft': 60.0, 'target_y_ft': 240.0, 'launch_angle_deg': 28.0}):
        resp = client.post('/api/debug/hit', json=body)
        assert resp.status_code == 200
        data = resp.get_json()
        assert 'active_defense' in data
        defense = data['active_defense']
        assert set(defense['fielders'].keys()) == {'P', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF'}
        assert 'catcher' in defense
        assert defense['catcher']['position_id'] == 'C'
        for entry in (*defense['fielders'].values(), defense['catcher']):
            for key in (
                'sprint_speed_fps',
                'reaction_delay_s',
                'route_efficiency',
                'fielding',
                'range',
                'reaction',
                'baseball_iq',
                'arm_strength',
                'transfer_speed',
            ):
                assert key in entry and isinstance(entry[key], float)
