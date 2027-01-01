#!/usr/bin/env python3

import json
import math
import time
from pathlib import Path
import sys

import pytest


from backend.api.app import create_app
from backend.database.db import get_player
from backend.engine.game_engine.physics import ball_flight
from backend.engine.game_engine.physics.ball_flight import compute_batted_ball_trace
from backend.engine.game_engine import GameEngine


def _game(seed=42, batter_id=4):
    pitcher = get_player(1)
    batter = get_player(batter_id)
    away = {
        'name': 'Away',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    home = {
        'name': 'Home',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    return GameEngine(home, away, 'Home', 'Away', seed=seed)


def _assert_within_pct(actual, expected, pct, label):
    tolerance = abs(expected) * pct
    assert abs(actual - expected) <= tolerance, (
        f'{label}: expected {expected} +/- {tolerance:.2f}, got {actual}'
    )


def test_flight_benchmarks_match_calibration_table():
    cases = [
        (108.0, 28.0, -12.0, 422.0, 4.88, 96.0),
        (105.0, 30.0, 0.0, None, 4.8, None),
        (104.0, 16.0, 14.0, 328.0, 2.82, 38.0),
        (94.0, 36.0, 0.0, None, 5.06, None),
        (76.0, 62.0, 8.0, 178.0, 5.24, 114.0),
        (102.0, 3.0, -18.0, 340.0, None, 3.9),
    ]

    for ev, launch, spray, distance, hang, apex in cases:
        trace = compute_batted_ball_trace(ev, launch, spray)
        assert trace is not None

        if distance is not None:
            _assert_within_pct(trace['distance_ft'], distance, 0.12, 'distance')
        if hang is not None:
            _assert_within_pct(trace['hang_time_s'], hang, 0.10, 'hang time')
        if apex is not None:
            _assert_within_pct(trace['apex_height_ft'], apex, 0.25, 'apex')

    grounder = compute_batted_ball_trace(102.0, 3.0, -18.0)
    assert grounder['hang_time_s'] >= 1.0
    assert grounder['distance_ft'] > 250.0

    trace = compute_batted_ball_trace(105.0, 30.0, 0.0)
    assert 390.0 <= trace['distance_ft'] <= 420.0


def test_spray_sign_and_samples_are_consistent():
    right = compute_batted_ball_trace(100.0, 25.0, 45.0)
    left = compute_batted_ball_trace(100.0, 25.0, -45.0)
    center = compute_batted_ball_trace(100.0, 25.0, 0.0)

    assert right['landing_x_ft'] > 0
    assert right['landing_y_ft'] > 0
    assert left['landing_x_ft'] < 0
    assert left['landing_y_ft'] > 0
    assert abs(center['landing_x_ft']) <= 0.1
    assert center['landing_y_ft'] > 0

    for trace in (right, left, center):
        samples = trace['samples']
        assert len(samples) == trace['sample_count']
        assert 16 <= len(samples) <= 48
        assert samples[0] == [0.0, 0.0, 3.0, 0.0]
        assert samples[-1] == [
            round(trace['landing_x_ft'], 2),
            round(trace['landing_y_ft'], 2),
            0.0,
            round(trace['hang_time_s'], 3),
        ]
        assert all(point[2] >= 0.0 for point in samples)

        expected_distance = math.hypot(trace['landing_x_ft'], trace['landing_y_ft'])
        assert abs(trace['distance_ft'] - expected_distance) <= 0.2


def test_degenerate_inputs_do_not_raise():
    for ev, launch, spray in [
        (0.0, -30.0, -80.0),
        (200.0, 85.0, 80.0),
        (-5.0, 0.0, 0.0),
        (100.0, -30.0, 10.0),
        (100.0, 89.0, -80.0),
    ]:
        trace = compute_batted_ball_trace(ev, launch, spray)
        assert trace is not None
        assert 16 <= len(trace['samples']) <= 48
        assert trace['hang_time_s'] > 0

    assert compute_batted_ball_trace(None, 20.0, 0.0) is None
    assert compute_batted_ball_trace(100.0, None, 0.0) is None
    assert compute_batted_ball_trace(100.0, 20.0, None) is None

    ground_contact = compute_batted_ball_trace(
        100.0, 20.0, 0.0, contact_height_ft=0.0
    )
    assert ground_contact['samples'][0] == [0.0, 0.0, 0.0, 0.0]


def test_solver_is_deterministic_and_fast():
    first = compute_batted_ball_trace(108.0, 28.0, -12.0)
    second = compute_batted_ball_trace(108.0, 28.0, -12.0)
    assert first == second

    started = time.perf_counter()
    for _ in range(5000):
        compute_batted_ball_trace(100.0, 20.0, 5.0)
    elapsed = time.perf_counter() - started
    # Keep headroom for shared CI runners competing with pytest-xdist workers (<1ms/solve).
    assert elapsed < 5.0, f'5000 flight solves took {elapsed:.3f}s'


def test_feature_flag_disables_trace(monkeypatch):
    monkeypatch.setattr(ball_flight, 'BALL_FLIGHT_TRACE_ENABLED', False)
    assert compute_batted_ball_trace(108.0, 28.0, -12.0) is None


def test_batted_ball_is_attached_only_to_in_play_results():
    game = _game(seed=2026)
    in_play_seen = False
    non_contact_seen = False

    for _ in range(200):
        if game.game_over:
            break
        result = game.pitch()
        if result.get('status') != 'success':
            break
        pitch = result['pitch_details']
        outcome = pitch.get('pitch_result')
        trace = pitch.get('batted_ball')

        if outcome in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN', 'IN_PLAY_OUT', 'FOUL'):
            in_play_seen = True
            assert trace is not None
            assert 16 <= trace['sample_count'] <= 48
            assert trace['samples'][0] == [0.0, 0.0, 3.0, 0.0]
            assert isinstance(pitch.get('spray_angle_deg'), float)
        elif outcome in ('BALL', 'CALLED_STRIKE', 'SWINGING_STRIKE'):
            non_contact_seen = True
            assert trace is None

        if in_play_seen and non_contact_seen:
            break

    assert in_play_seen, 'seeded sequence did not produce an in-play ball'
    assert non_contact_seen, 'seeded sequence did not produce a non-contact result'


def test_ai_foul_outcome_includes_batted_ball():
    game = _game(seed=2026)
    foul_seen = False
    for _ in range(200):
        if game.game_over:
            break
        result = game.pitch()
        if result.get('status') != 'success':
            break
        pitch = result['pitch_details']
        if pitch.get('pitch_result') == 'FOUL':
            foul_seen = True
            trace = pitch.get('batted_ball')
            assert trace is not None
            assert len(trace['samples']) >= 2
            assert trace['hang_time_s'] > 0
            break
    assert foul_seen, 'seeded sequence did not produce a foul ball'


def test_api_response_includes_batted_ball_for_in_play():
    client = create_app().test_client()
    found = False

    for seed in (4242, 5151, 6060):
        client.post('/api/start_game', json={'seed': seed})
        for _ in range(120):
            response = client.post(
                '/api/pitch',
                json={
                    'pitch_intent': 'STRIKE',
                    'target_zone': 'heart',
                    'batter_approach': 'AUTO',
                },
            )
            if response.status_code != 200:
                break
            body = response.get_json()
            if body.get('status') != 'success':
                break
            pitch = body['pitch_details']
            outcome = pitch.get('pitch_result')
            if outcome in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN', 'IN_PLAY_OUT'):
                trace = pitch.get('batted_ball')
                assert trace is not None
                assert 16 <= len(trace['samples']) <= 48
                assert len(json.dumps(trace)) < 4096
                assert isinstance(pitch.get('spray_angle_deg'), float)
                found = True
                break
        if found:
            break

    assert found, 'API simulation did not produce an in-play batted ball'


def test_trace_flag_does_not_change_seeded_outcomes(monkeypatch):
    def collect():
        game = _game(seed=777)
        rows = []
        for _ in range(12):
            thrown = game.throw_pitch()
            if thrown.get('status') != 'success':
                break
            resolved = game.resolve_pitch()
            if resolved.get('status') != 'success':
                break
            pitch = resolved['pitch_details']
            rows.append(
                (
                    pitch.get('pitch_result'),
                    pitch.get('exit_velocity_mph'),
                    pitch.get('launch_angle_deg'),
                    pitch.get('spray_angle_deg'),
                )
            )
        return rows

    with_trace = collect()
    monkeypatch.setattr(ball_flight, 'BALL_FLIGHT_TRACE_ENABLED', False)
    without_trace = collect()

    assert with_trace == without_trace
    assert any(row[1] is not None for row in with_trace)


def test_solve_air_motion_returns_calibrated_kinematics_and_handles_edge_cases(monkeypatch):
    from backend.engine.game_engine.physics import solve_air_motion
    from backend.engine.game_engine.physics.ball_flight import _sample_air_at_time

    air = solve_air_motion(108.0, 28.0, contact_height_ft=3.0)
    assert air['t_hang'] == pytest.approx(4.88, rel=0.10)
    assert air['d_landing'] == pytest.approx(422.0, rel=0.12)
    assert air['apex_height'] == pytest.approx(96.0, rel=0.25)
    assert air['travel'] == pytest.approx(air['v0xy'] * air['t_hang'])
    assert 0.0 <= air['c'] <= 0.95
    assert air['v_impact_xy'] > 0.0
    assert air['v_impact_z'] > 0.0

    trace = compute_batted_ball_trace(108.0, 28.0, -12.0)
    assert trace is not None
    assert abs(trace['hang_time_s'] - air['t_hang']) <= 0.35
    assert trace['distance_ft'] == pytest.approx(air['d_landing'], rel=0.08)
    assert trace['apex_height_ft'] == pytest.approx(air['apex_height'], rel=0.25)

    # Upper and lower input clamping
    upper = solve_air_motion(200.0, 90.0, contact_height_ft=10.0)
    assert upper['exit_velocity_mph'] == 125.0
    assert upper['launch_angle_deg'] == 85.0
    assert upper['contact_height_ft'] == 6.0
    assert upper['t_hang'] >= 0.05
    assert 1.0 <= upper['g_eff'] <= 250.0
    assert upper['d_landing'] > 0.0

    lower = solve_air_motion(10.0, -50.0, contact_height_ft=-2.0)
    assert lower['exit_velocity_mph'] == 30.0
    assert lower['launch_angle_deg'] == -30.0
    assert lower['contact_height_ft'] == 0.0
    assert lower['t_hang'] == 0.05

    # Low-launch ground-contact hit exercises t_hang and g_eff floors
    floor_case = solve_air_motion(30.0, 0.01, contact_height_ft=0.0)
    assert floor_case['t_hang'] == 0.05
    assert floor_case['g_eff'] == 1.0

    # Defensive abs(v0xy) < 1e-6 guard
    monkeypatch.setattr(ball_flight.math, 'cos', lambda _rad: 0.0)
    zero_xy = solve_air_motion(90.0, 85.0, contact_height_ft=3.0)
    assert zero_xy['d_landing'] == 0.0
    assert zero_xy['c'] == 0.0
    assert zero_xy['v_impact_xy'] == 0.0

    # Boundary sampling at t=0 and t=t_hang
    s_0, z_0 = _sample_air_at_time(air, 0.0)
    s_end, z_end = _sample_air_at_time(air, air['t_hang'])
    assert (s_0, z_0) == (0.0, 3.0)
    assert s_end == pytest.approx(air['d_landing'], abs=1e-6)
    assert z_end == pytest.approx(0.0, abs=1e-6)


def test_evaluate_fair_ball_path_uses_mlb_path_rules():
    from backend.engine.game_engine.physics.ball_flight import (
        evaluate_fair_ball_path,
        integrate_batted_ball,
    )

    # Fair touchdown past 1B that caroms/rolls foul remains fair
    carom = integrate_batted_ball(105.0, 11.0, 39.0, backspin_rpm=1200.0, sidespin_rpm=2500.0)
    assert abs(carom.states[-1].x) > carom.states[-1].y
    is_fair, _ = evaluate_fair_ball_path(carom)
    assert is_fair is True

    # Fair infield grounder passing 1B bag plane before rolling foul is fair; stopping foul before bag is foul
    infield_foul = integrate_batted_ball(55.0, 2.0, 43.0, backspin_rpm=0.0, sidespin_rpm=2400.0)
    is_fair_early, _ = evaluate_fair_ball_path(infield_foul)
    assert is_fair_early is False


def test_wall_constants_and_trajectory_contracts_and_budget():
    from backend.engine.game_engine.physics.ball_flight import (
        BALL_RADIUS_FT,
        EVENT_BOUNCE,
        EVENT_DEFLECT,
        EVENT_OVER_WALL_HR,
        EVENT_REST,
        EVENT_TOUCHDOWN,
        EVENT_WALL_HIT,
        MAX_TRACE_SAMPLES,
        MIN_TRACE_SAMPLES,
        TRACE_JSON_BUDGET_BYTES,
        TRAJECTORY_EVENT_TYPES,
        WALL_HEIGHT_FT,
        WALL_RAIL_HEIGHT_FT,
        WALL_SWEEP_MAX_DEG,
        WALL_SWEEP_MIN_DEG,
        WALL_TOTAL_HEIGHT_FT,
        BallState,
        BattedBallTrajectory,
        TrajectoryEvent,
        is_within_wall_sweep,
    )

    assert (WALL_SWEEP_MIN_DEG, WALL_SWEEP_MAX_DEG) == (-48.0, 48.0)
    assert (WALL_HEIGHT_FT, WALL_RAIL_HEIGHT_FT, WALL_TOTAL_HEIGHT_FT) == (8.0, 0.5, 8.5)
    assert BALL_RADIUS_FT == pytest.approx(0.121)
    assert (MIN_TRACE_SAMPLES, MAX_TRACE_SAMPLES, TRACE_JSON_BUDGET_BYTES) == (16, 48, 4096)
    assert TRAJECTORY_EVENT_TYPES == frozenset({
        EVENT_TOUCHDOWN, EVENT_BOUNCE, EVENT_WALL_HIT, EVENT_OVER_WALL_HR, EVENT_DEFLECT, EVENT_REST
    })
    assert is_within_wall_sweep(-48.0) is True and is_within_wall_sweep(49.0) is False

    evt = TrajectoryEvent(EVENT_WALL_HIT, 0.0, (0.0, 350.0, 4.256))
    assert evt.to_wire_dict() == {'t': 0.0, 'type': 'WALL_HIT', 'p': [0.0, 350.0, 4.26]}

    with pytest.raises(ValueError):
        BallState(float('nan'), 0.0, 3.0, 0.0, 100.0, 20.0, 0.0, 0.0, 0.0)
    with pytest.raises(TypeError):
        BallState(True, 0.0, 3.0, 0.0, 100.0, 20.0, 0.0, 0.0, 0.0)

    # Single-state / zero-duration trajectory must not divide by zero
    single = BattedBallTrajectory(
        states=(BallState(0.0, 0.0, 3.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),),
        events=(TrajectoryEvent(EVENT_REST, 0.0, (0.0, 0.0, 3.0)),),
    )
    assert single.position_at_t(0.5) == (0.0, 0.0, 3.0)
    assert single.velocity_at_t(0.5) == (0.0, 0.0, 0.0)
    assert len(single.samples_until(0.0)) == MIN_TRACE_SAMPLES

    states = (
        BallState(0.0, 0.0, 3.0, 0.0, 100.0, 50.0, 0.0, 0.0, 0.0),
        BallState(0.0, 100.0, 20.0, 0.0, 90.0, 0.0, 0.0, 0.0, 1.0),
        BallState(0.0, 180.0, 0.0, 0.0, 60.0, -30.0, 0.0, 0.0, 2.0),
        BallState(0.0, 180.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0),
    )
    events = (
        TrajectoryEvent(EVENT_TOUCHDOWN, 2.0, (0.0, 180.0, 0.0)),
        TrajectoryEvent(EVENT_REST, 2.0, (0.0, 180.0, 0.0)),
    )
    traj = BattedBallTrajectory(states=states, events=events, backspin_rpm=0.0, sidespin_rpm=0.0)
    assert traj.position_at_t(-1.0) == (0.0, 0.0, 3.0)
    assert traj.position_at_t(0.5) == pytest.approx((0.0, 50.0, 11.5))
    assert traj.position_at_t(10.0) == (0.0, 180.0, 0.0)
    assert traj.velocity_at_t(0.5) == pytest.approx((0.0, 95.0, 25.0))

    samples = traj.samples_until(2.0)
    assert MIN_TRACE_SAMPLES <= len(samples) <= MAX_TRACE_SAMPLES
    assert samples[0][3] == 0.0 and samples[-1][3] == pytest.approx(2.0)
    assert all(samples[i][3] >= samples[i - 1][3] for i in range(1, len(samples)))

    # Worst-case 45-sample rebound + events + throws + play_simulation stays < 4096 bytes
    worst_samples = [
        [round(i * 7.5, 2), round(350.0 - abs(i - 30) * 3.0, 2), round(max(0.0, 8.0 - 0.2 * i), 2), round(i * 0.12, 3)]
        for i in range(45)
    ]
    worst_payload = {
        'exit_velocity_mph': 106.4, 'launch_angle_deg': 19.2, 'spray_angle_deg': 31.0,
        'hang_time_s': 4.15, 'apex_height_ft': 44.2, 'distance_ft': 355.0,
        'landing_x_ft': 240.0, 'landing_y_ft': 305.0,
        'sample_count': 45, 'samples': worst_samples,
        'events': [evt.to_wire_dict(), *[e.to_wire_dict() for e in events]],
        'backspin_rpm': 1950.0, 'sidespin_rpm': -320.0,
        'throws': [{'thrower_id': 'RF', 'receiver_id': '2B', 'target_base': '2B', 'throw_start_time_s': 4.85, 'ball_arrival_time_s': 6.42, 'samples': [[round(240.0 - j * 24.0, 2), round(305.0 - j * 18.0, 2), 4.0, round(4.85 + j * 0.17, 3)] for j in range(10)]}],
        'play_simulation': {'call': 'DOUBLE', 'runs': 0, 'rbi': 0, 'outs_recorded': 0, 'runners': [{'key': 'batter', 'runner_id': 1, 'start_base': 'HOME', 'end_base': '2B', 'is_out': False, 'scored': False, 'safe': True}]},
        'model_version': '3d-collision-v1',
    }
    assert len(json.dumps(worst_payload)) < TRACE_JSON_BUDGET_BYTES


def test_3d_magnus_carry_and_lateral_curve():
    from backend.engine.game_engine.physics.ball_flight import integrate_batted_ball

    backspin = integrate_batted_ball(100.0, 26.0, 0.0, backspin_rpm=2400.0, sidespin_rpm=0.0, wall_enabled=False)
    topspin = integrate_batted_ball(100.0, 26.0, 0.0, backspin_rpm=-1500.0, sidespin_rpm=0.0, wall_enabled=False)
    td_back = next(e for e in backspin.events if e.event_type == 'TOUCHDOWN')
    td_top = next(e for e in topspin.events if e.event_type == 'TOUCHDOWN')
    assert td_back.pos[1] > td_top.pos[1] + 50.0

    slice_rf = integrate_batted_ball(100.0, 20.0, 0.0, backspin_rpm=1500.0, sidespin_rpm=1800.0)
    hook_lf = integrate_batted_ball(100.0, 20.0, 0.0, backspin_rpm=1500.0, sidespin_rpm=-1800.0)
    assert slice_rf.states[-1].x > 8.0
    assert hook_lf.states[-1].x < -8.0


def test_wall_collision_carom_vs_over_wall_hr_and_rolling_wall_bounce():
    from backend.engine.game_engine.physics.ball_flight import (
        EVENT_OVER_WALL_HR,
        EVENT_REST,
        EVENT_TOUCHDOWN,
        EVENT_WALL_HIT,
        WALL_TOTAL_HEIGHT_FT,
        BallState,
        fence_distance_for_spray,
        integrate_batted_ball,
    )

    # Low screamer into 350 ft RF corner hits below 8.5 ft rail and caroms inward
    wall_liner = integrate_batted_ball(114.0, 15.0, 42.0, backspin_rpm=1400.0)
    wall_evts = [e for e in wall_liner.events if e.event_type == EVENT_WALL_HIT]
    assert len(wall_evts) >= 1
    assert wall_evts[0].pos[2] <= WALL_TOTAL_HEIGHT_FT
    fence_r = fence_distance_for_spray(42.0)
    end_r = math.hypot(wall_liner.states[-1].x, wall_liner.states[-1].y)
    assert end_r < fence_r
    assert wall_liner.events[-1].event_type == EVENT_REST

    # High drive clears 8.5 ft rail -> OVER_WALL_HR
    hr_fly = integrate_batted_ball(108.0, 28.0, 25.0, backspin_rpm=2200.0)
    assert any(e.event_type == EVENT_OVER_WALL_HR for e in hr_fly.events)

    # Hard grounder rolling into wall base rebounds inward instead of clamping
    roll_start = BallState(0.0, 390.0, 0.05, 0.0, 75.0, -15.0, 0.0, 0.0, 0.0)
    rolling_wall = integrate_batted_ball(100.0, 0.0, 0.0, initial_state=roll_start)
    assert any(e.event_type == EVENT_WALL_HIT and e.pos[2] == 0.0 for e in rolling_wall.events)
    assert math.hypot(rolling_wall.states[-1].x, rolling_wall.states[-1].y) < fence_distance_for_spray(0.0)

    # Earliest TOI sub-stepping: ground bounce then wall hit inside a single 0.02s step
    near_corner = BallState(0.0, 419.5, 0.20, 0.0, 150.0, -90.0, 0.0, 0.0, 0.0)
    sub = integrate_batted_ball(105.0, 0.0, 0.0, initial_state=near_corner, start_time_s=0.0)
    types = [e.event_type for e in sub.events]
    assert EVENT_TOUCHDOWN in types and EVENT_WALL_HIT in types
    assert types.index(EVENT_TOUCHDOWN) < types.index(EVENT_WALL_HIT)


def test_arbitrary_state_deflection_restart_is_deterministic():
    from backend.engine.game_engine.physics.ball_flight import (
        EVENT_DEFLECT,
        append_deflection,
        integrate_batted_ball,
    )

    base = integrate_batted_ball(98.0, 18.0, -15.0, backspin_rpm=1600.0)
    d1 = append_deflection(base, t_deflect=1.2, deflected_vel=(-25.0, 35.0, 12.0), deflected_spin=(400.0, -200.0))
    d2 = append_deflection(base, t_deflect=1.2, deflected_vel=(-25.0, 35.0, 12.0), deflected_spin=(400.0, -200.0))
    assert d1 == d2
    assert any(e.event_type == EVENT_DEFLECT and e.t_s == pytest.approx(1.2) for e in d1.events)

