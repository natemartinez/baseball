import pytest
import sys
from pathlib import Path


from backend.api.app import create_app
from backend.engine.batting_engine.contact import (
    fielder_for_landing,
    resolve_contact_outcome,
)


def test_contact_outcome_maps_landing_to_result():
    home_run = resolve_contact_outcome(110, 30, 0)
    assert home_run['call'] == 'HOME_RUN'
    assert home_run['is_in_play'] is True
    assert home_run['batted_ball'] is not None

    # 324 ft to center field lands 6 ft from the CF's standard spot.
    caught = resolve_contact_outcome(100, 20, 0)
    assert caught['call'] == 'IN_PLAY_OUT'
    assert caught['fielder_name'] == 'CF'
    assert caught['batted_ball'] is not None

    # 297 ft into the right-field gap lands outside all fielder radii -> double.
    gap = resolve_contact_outcome(95, 20, 40)
    assert gap['call'] == 'DOUBLE'
    assert gap['fielder_name'] is None

    weak = resolve_contact_outcome(119.3, -25.0, -8.0)
    assert weak['call'] == 'SINGLE'
    assert weak['fielder_name'] is None
    assert weak['batted_ball'] is not None


def test_short_grounder_in_front_of_plate_is_not_an_automatic_out():
    # Grounder through the P/SS middle gap rolls past the infielders and is an infield/outfield hit
    contact = resolve_contact_outcome(119.3, -25.0, -8.0)
    assert contact['call'] == 'SINGLE'
    assert contact['batted_ball']['landing_y_ft'] >= 100.0
    assert contact['fielder_name'] is None


def test_routine_grounders_are_fielded_by_infielders():
    # Routine grounder toward SS (-18 deg, 92 mph) reaches SS depth and is an out
    ss_grounder = resolve_contact_outcome(92.0, 2.0, -18.0)
    assert ss_grounder['call'] == 'IN_PLAY_OUT'
    assert ss_grounder['fielder_name'] == 'SS'
    assert 'Ground out to SS' in ss_grounder['description']

    # Routine grounder toward 2B (+18 deg, 92 mph) reaches 2B depth and is an out
    second_grounder = resolve_contact_outcome(92.0, 2.0, 18.0)
    assert second_grounder['call'] == 'IN_PLAY_OUT'
    assert second_grounder['fielder_name'] == '2B'
    assert 'Ground out to 2B' in second_grounder['description']


def test_routine_ground_out_has_realistic_transit_time():
    out_play = resolve_contact_outcome(92.0, 2.0, -18.0)
    assert out_play['call'] == 'IN_PLAY_OUT'
    assert out_play['fielder_name'] == 'SS'
    trace = out_play['batted_ball']
    assert trace is not None
    # 123 ft to SS at 92 MPH should take 0.90s - 1.25s (NOT 4.26s)
    assert 0.90 <= trace['hang_time_s'] <= 1.25
    assert 16 <= len(trace['samples']) <= 48


def test_gap_grounders_roll_into_outfield_for_singles():
    # Scorcher through the P/SS middle gap (-8.0 deg) splits fielders into outfield
    gap_single = resolve_contact_outcome(105.0, 0.0, -8.0)
    assert gap_single['call'] == 'SINGLE'
    assert gap_single['batted_ball']['distance_ft'] >= 160.0


def test_fly_ball_inside_a_fielder_radius_is_an_out():
    center_fly = resolve_contact_outcome(95, 45, 0)
    assert center_fly['call'] == 'IN_PLAY_OUT'
    assert center_fly['fielder_name'] == 'CF'
    assert center_fly['fielder_distance_ft'] is not None
    assert center_fly['fielder_distance_ft'] <= center_fly['fielder_responsibility_radius_ft']
    assert center_fly.get('fielder_responsibility_radius_ft') is not None


def test_contact_outcome_foul_has_trace():
    foul = resolve_contact_outcome(95, 20, 60)
    assert foul['call'] == 'FOUL'
    assert foul['is_in_play'] is False
    assert foul['batted_ball'] is not None
    assert len(foul['batted_ball']['samples']) >= 2
    assert foul['batted_ball']['hang_time_s'] > 0


def test_contact_outcome_is_deterministic():
    first = resolve_contact_outcome(104.3, 22.1, -12.5)
    second = resolve_contact_outcome(104.3, 22.1, -12.5)
    assert first == second


def test_contact_outcome_invalid_inputs_return_none():
    assert resolve_contact_outcome(float('nan'), 20, 0) is None
    assert resolve_contact_outcome(None, 20, 0) is None


def test_all_ai_in_play_results_follow_fielder_reach_rule(make_game):
    """Every out lands inside a fielder radius; every hit lands outside them."""
    game = make_game(seed=2026, batter_id=4)
    outs = []
    hits = 0

    for _ in range(600):
        if game.game_over:
            break
        result = game.pitch()
        if result.get('status') != 'success':
            break

        details = result['pitch_details']
        call = details.get('pitch_result')
        if call not in ('IN_PLAY_OUT', 'SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN'):
            continue

        trace = details.get('batted_ball')
        assert trace is not None

        if call == 'IN_PLAY_OUT':
            assert trace.get('fielded') is True, (
                f'Unfielded out at ({trace["landing_x_ft"]}, '
                f'{trace["landing_y_ft"]})'
            )
            outs.append((trace.get('fielder_id'), trace['landing_y_ft']))
        else:
            # Home runs clear the fence even if their landing point is within
            # a deep outfielder's circle; airborne hits must land outside reach.
            # Grounders that pierce the infield are base hits even if they roll
            # to a stop in an outfielder's territory.
            launch_deg = details.get('launch_angle_deg')
            if call != 'HOME_RUN' and (launch_deg is None or launch_deg >= 10.0):
                assert trace.get('fielding_type') not in (
                    'ROUTINE_FLY_CATCH',
                    'RUNNING_CATCH',
                    'SLIDING_CATCH',
                    'WALL_LEAP',
                ), f'{call} was caught airborne ({trace.get("fielding_type")})'
                if trace.get('fielding_type') == 'GROUND_SCOOP':
                    from backend.engine.game_engine.physics.fielder_intercept import solve_continuous_ball_flight
                    motion = solve_continuous_ball_flight(
                        details['exit_velocity_mph'],
                        launch_deg,
                        details['spray_angle_deg'],
                        backspin_rpm=trace.get('backspin_rpm'),
                        sidespin_rpm=trace.get('sidespin_rpm'),
                    )
                    assert trace['hang_time_s'] > motion['t_hang'] + 0.05, (
                        f"{call} scooped on ground at {trace['hang_time_s']}s vs "
                        f"t_hang={motion['t_hang']}s (fielder arrived at landing!)"
                    )
            hits += 1

    assert outs and hits
    # Outs must be spread across the field, not clustered in front of home.
    assert len({fielder_id for fielder_id, _ in outs}) >= 3
    assert max(depth for _, depth in outs) > 150.0


def test_engine_contact_override_and_swing_miss(make_game):
    game = make_game(seed=2026, batter_id=4)
    assert game.throw_pitch(pitch_intent='STRIKE', target_zone='heart')['status'] == 'success'

    resolved = game.resolve_pitch(
        contact={
            'contacted': True,
            'exit_velocity_mph': 110,
            'launch_angle_deg': 30,
            'spray_angle_deg': 0,
        }
    )
    details = resolved['pitch_details']
    assert details['batter_decision'] == 'SWING'
    assert details['pitch_result'] == 'HOME_RUN'
    assert details['exit_velocity_mph'] == 110.0
    assert details['batted_ball'] is not None

    miss_game = make_game(seed=2026, batter_id=4)
    miss_game.throw_pitch(pitch_intent='STRIKE', target_zone='heart')
    missed = miss_game.resolve_pitch(contact={'contacted': False})
    assert missed['pitch_details']['pitch_result'] == 'SWINGING_STRIKE'
    assert missed['pitch_details']['batted_ball'] is None


def test_engine_contact_foul_has_no_trace(make_game):
    game = make_game(seed=2026, batter_id=4)
    game.throw_pitch(pitch_intent='STRIKE', target_zone='heart')
    resolved = game.resolve_pitch(
        contact={
            'contacted': True,
            'exit_velocity_mph': 95,
            'launch_angle_deg': 20,
            'spray_angle_deg': 60,
        }
    )
    assert resolved['pitch_details']['pitch_result'] == 'FOUL'
    assert resolved['pitch_details']['batted_ball'] is not None
    assert len(resolved['pitch_details']['batted_ball']['samples']) >= 2


def test_take_resolution_is_unchanged_without_contact(make_game):
    game = make_game(seed=2026, batter_id=4)
    game.throw_pitch(pitch_intent='STRIKE', target_zone='heart')
    resolved = game.resolve_pitch(batter_decision='TAKE')
    details = resolved['pitch_details']
    assert details['batter_decision'] == 'TAKE'
    assert details['pitch_result'] in ('CALLED_STRIKE', 'BALL')


def test_api_resolve_accepts_contact_report():
    client = create_app().test_client()
    client.post('/api/start_game', json={'seed': 2026})
    thrown = client.post(
        '/api/pitch/throw',
        json={'pitch_intent': 'STRIKE', 'target_zone': 'heart'},
    )
    assert thrown.status_code == 200

    response = client.post(
        '/api/pitch/resolve',
        json={
            'batter_decision': 'SWING',
            'contact': {
                'contacted': True,
                'exit_velocity_mph': 110,
                'launch_angle_deg': 30,
                'spray_angle_deg': 0,
            },
        },
    )
    assert response.status_code == 200
    body = response.get_json()
    details = body['pitch_details']
    assert details['pitch_result'] == 'HOME_RUN'
    assert details['batter_decision'] == 'SWING'
    assert details['batted_ball'] is not None


def test_api_invalid_contact_degrades_to_swing_miss():
    client = create_app().test_client()
    client.post('/api/start_game', json={'seed': 2026})
    client.post(
        '/api/pitch/throw',
        json={'pitch_intent': 'STRIKE', 'target_zone': 'heart'},
    )
    response = client.post(
        '/api/pitch/resolve',
        json={'batter_decision': 'SWING', 'contact': {'contacted': True}},
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body['pitch_details']['pitch_result'] == 'SWINGING_STRIKE'


def test_resolve_contact_outcome_emits_enriched_fielding_telemetry():
    res = resolve_contact_outcome(95.0, 20.0, 0.0)
    assert res is not None
    assert "batted_ball" in res
    trace = res["batted_ball"]
    assert "fielded" in trace
    assert "fielder_id" in trace
    assert "fielding_type" in trace
    assert "fielder_start" in trace
    assert "intercept_point" in trace
    assert 16 <= len(trace["samples"]) <= 48
    assert trace["samples"][-1][3] == pytest.approx(trace["hang_time_s"], abs=0.02)


def test_home_run_prescreening_bypasses_fielding():
    # 110 mph at 30 deg to center field clears the fence on the fly
    res = resolve_contact_outcome(110.0, 30.0, 0.0)
    assert res["call"] == "HOME_RUN"
    trace = res["batted_ball"]
    assert trace["fielded"] is False
    assert trace["fielding_type"] == "HOME_RUN"


def test_infield_grounder_out_vs_outfield_base_hit():
    # Routine grounder straight to SS (-18 deg)
    ground_out = resolve_contact_outcome(92.0, 2.0, -18.0)
    assert ground_out["call"] == "IN_PLAY_OUT"
    assert ground_out["batted_ball"]["fielded"] is True
    assert ground_out["batted_ball"]["fielder_id"] == "SS"
    assert ground_out["batted_ball"]["fielding_type"] in ("GROUND_SCOOP", "BACKHAND_PICK")

    # Rocket grounder through the P/SS middle gap (105 mph, -8.0 deg) reaches outfield grass
    gap_hit = resolve_contact_outcome(105.0, 0.0, -8.0)
    assert gap_hit["call"] in ("SINGLE", "DOUBLE")


def test_outfield_ball_touching_turf_is_clean_hit_with_retrieval_metadata():
    # Line drive into shallow left-center (92 mph, 16 deg launch, -15 spray)
    # Drops onto outfield grass at ~246 ft in front of LF, then fielded by LF on the bounce
    res = resolve_contact_outcome(92.0, 16.0, -15.0)
    assert res is not None
    assert res["call"] in ("DOUBLE", "SINGLE")
    batted = res["batted_ball"]
    assert batted["fielded"] is True
    assert batted["fielding_type"] == "GROUND_SCOOP"
    assert batted["is_clean_hit"] is True

    # And check that an airborne catch has is_clean_hit is False
    caught = resolve_contact_outcome(95.0, 25.0, 0.0)
    assert caught["call"] == "IN_PLAY_OUT"
    assert caught["batted_ball"]["is_clean_hit"] is False


def test_base_hits_classified_by_depth_speed_and_emit_throw_telemetry():
    class _FixedRng:
        def __init__(self, value):
            self.value = value

        def random(self):
            return self.value

    rng = _FixedRng(0.99)

    # Deep left-center gap hit (~304 ft) -> DOUBLE with throw/retrieval telemetry.
    deep_gap = resolve_contact_outcome(104.0, 16.0, -15.0, batter_speed=75.0, rng=rng)
    assert deep_gap['call'] == 'DOUBLE'
    assert deep_gap['batted_ball']['is_clean_hit'] is True
    assert 'Double' in deep_gap['description']
    throw = deep_gap['batted_ball']['throw']
    assert throw is not None
    assert throw['target_base'] in ('2B', '3B', 'HOME')
    assert throw['ball_arrival_time_s'] > 0
    assert 'is_error' in throw

    # Deep left-center alley shot (~389.5 ft, stays under fence) -> TRIPLE.
    deep_liner = resolve_contact_outcome(102.0, 38.0, -12.0, batter_speed=75.0, rng=rng)
    assert deep_liner['call'] == 'TRIPLE'
    assert deep_liner['batted_ball']['is_clean_hit'] is True
    assert 'Triple' in deep_liner['description']
    assert deep_liner['batted_ball']['throw'] is not None

    # Shallow outfield blooper (~246 ft) remains a SINGLE.
    shallow = resolve_contact_outcome(92.0, 16.0, -15.0, batter_speed=75.0, rng=rng)
    assert shallow['call'] == 'SINGLE'
    assert shallow['batted_ball']['is_clean_hit'] is True
    assert shallow['batted_ball']['throw'] is not None

    # Grounder through the P/SS middle gap remains a SINGLE.
    grounder = resolve_contact_outcome(105.0, 0.0, -8.0, batter_speed=75.0, rng=rng)
    assert grounder['call'] == 'SINGLE'
    assert grounder['batted_ball']['is_clean_hit'] is True

    # Speed matters: the same deep gap ball is extra bases for a fast runner,
    # but only a single for a very slow runner.
    elite = resolve_contact_outcome(104.0, 16.0, -15.0, batter_speed=95.0, rng=rng)
    slow = resolve_contact_outcome(104.0, 16.0, -15.0, batter_speed=15.0, rng=rng)
    assert elite['call'] in ('DOUBLE', 'TRIPLE')
    assert slow['call'] == 'SINGLE'


def test_infield_ground_out_responsibility_radius_reflects_calibrated_reach():
    ss_out = resolve_contact_outcome(92.0, 2.0, -18.0)
    assert ss_out is not None
    assert ss_out['call'] == 'IN_PLAY_OUT'
    assert ss_out['fielder_distance_ft'] <= ss_out['fielder_responsibility_radius_ft']
    assert 26.0 <= ss_out['fielder_responsibility_radius_ft'] < 50.0


def test_calibrated_gap_fly_and_comebacker_produce_clean_hits():
    alley_fly = resolve_contact_outcome(98.0, 25.0, -18.0)
    assert alley_fly['call'] in ('DOUBLE', 'TRIPLE')
    assert alley_fly['batted_ball']['is_clean_hit'] is True

    corner_alley_fly = resolve_contact_outcome(100.0, 22.0, -35.0)
    assert corner_alley_fly['call'] in ('DOUBLE', 'TRIPLE')
    assert corner_alley_fly['batted_ball']['is_clean_hit'] is True

    comebacker = resolve_contact_outcome(92.0, 0.0, -4.3)
    assert comebacker['call'] == 'SINGLE'
    assert comebacker['batted_ball']['is_clean_hit'] is True


def test_airborne_catch_under_ball_is_in_play_out_not_single():
    """
    Fly balls where a fielder reaches the ball at or before landing must be
    scored IN_PLAY_OUT, never SINGLE / GROUND_SCOOP.
    """
    catch_cases = [
        (78.0, 32.0, -4.0),
        (70.0, 42.0, -16.0),
        (72.0, 36.0, -16.0),
        (92.0, 25.0, -15.0),
        (90.0, 26.0, -15.0),
        (90.0, 24.0, -15.0),
        (98.0, 30.0, -29.0),
    ]
    for ev, la, sp in catch_cases:
        co = resolve_contact_outcome(ev, la, sp)
        assert co['call'] == 'IN_PLAY_OUT', (
            f"ev={ev} la={la} sp={sp}: fielder got underneath ball at landing "
            f"but call={co['call']!r} ({co['batted_ball']['fielding_type']}) — should be IN_PLAY_OUT"
        )
        assert co['batted_ball']['is_clean_hit'] is False, (
            f"ev={ev} la={la} sp={sp}: is_clean_hit should be False for a catch"
        )


def test_foul_ball_trace_duration_and_landing_match_samples():
    """Foul traces must align hang_time_s and landing coords with samples[-1] so UI never teleports."""
    import math

    cases = [
        (90.0, -5.0, 55.0),   # foul grounder
        (95.0, 8.0, 60.0),    # foul low liner
        (95.0, 25.0, 60.0),   # foul fly ball
        (115.0, -10.0, -58.0),  # hard foul chopper
    ]
    for ev, la, sp in cases:
        res = resolve_contact_outcome(ev, la, sp)
        assert res is not None
        assert res['call'] == 'FOUL'
        trace = res['batted_ball']
        assert trace is not None
        last_sample = trace['samples'][-1]
        assert trace['hang_time_s'] == pytest.approx(last_sample[3], abs=0.02)
        assert trace['landing_x_ft'] == pytest.approx(last_sample[0], abs=0.2)
        assert trace['landing_y_ft'] == pytest.approx(last_sample[1], abs=0.2)
        assert trace['distance_ft'] == pytest.approx(
            math.hypot(last_sample[0], last_sample[1]), abs=0.5
        )


def test_every_fair_in_play_call_emits_always_chase_telemetry():
    from backend.engine.game_engine.fielding_logic import ActiveDefense
    from backend.engine.models.player import Player

    # 1. HOME_RUN: non-null chaser + wall intercept_point + chase_speed_fps, fielded=False, fielder_name=None
    hr = resolve_contact_outcome(110.0, 30.0, 0.0)
    assert hr is not None
    assert hr['call'] == 'HOME_RUN'
    assert hr['fielder_name'] is None
    hr_trace = hr['batted_ball']
    assert hr_trace['fielded'] is False
    assert hr_trace['is_clean_hit'] is True
    assert hr_trace['fielding_type'] == 'HOME_RUN'
    assert hr_trace['fielder_id'] == 'CF'
    assert hr_trace['fielder_name'] is not None
    assert hr_trace['fielder_start'] is not None and len(hr_trace['fielder_start']) == 2
    assert hr_trace['intercept_point'] == [0.0, 420.0, 0.0]
    assert hr_trace['chase_speed_fps'] is not None and hr_trace['chase_speed_fps'] > 20.0

    # 2. UNFIELDED wall/gap shot: non-null chaser + intercept_point + chase_speed_fps, fielded=False
    slow_players = [
        Player(name=f"Slow {pos}", position=pos, ratings={"speed": 10.0, "fielding": 10.0})
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF")
    ]
    slow_players.append(Player(name="Chaser RF", position="RF", ratings={"speed": 20.0, "fielding": 10.0}))
    slow_defense = ActiveDefense.from_lineup(slow_players)
    rf_state = slow_defense.get_fielder("RF")

    unfielded = resolve_contact_outcome(110.0, 12.0, 38.0, defense=slow_defense)
    assert unfielded is not None
    assert unfielded['call'] in ('SINGLE', 'DOUBLE', 'TRIPLE')
    assert unfielded['fielder_name'] is None
    u_trace = unfielded['batted_ball']
    assert u_trace['fielded'] is False
    assert u_trace['is_clean_hit'] is True
    assert u_trace['fielding_type'] == 'UNFIELDED'
    assert u_trace['fielder_id'] == 'RF'
    assert u_trace['fielder_name'] == 'Chaser RF'
    assert u_trace['fielder_start'] == [rf_state.x, rf_state.y]
    assert u_trace['intercept_point'] is not None and len(u_trace['intercept_point']) == 3
    assert u_trace['chase_speed_fps'] == pytest.approx(rf_state.sprint_speed_fps, abs=0.05)

    # 3. IN_PLAY_OUT and fielded SINGLE also carry chase_speed_fps and intercept_point
    out = resolve_contact_outcome(95.0, 30.0, 0.0)
    assert out['call'] == 'IN_PLAY_OUT'
    assert out['fielder_name'] == 'CF'
    assert out['batted_ball']['chase_speed_fps'] is not None
    assert out['batted_ball']['intercept_point'] is not None

    scoop_hit = resolve_contact_outcome(92.0, 16.0, -15.0)
    assert scoop_hit['call'] == 'SINGLE'
    assert scoop_hit['fielder_name'] is None
    assert scoop_hit['batted_ball']['chase_speed_fps'] is not None
    assert scoop_hit['batted_ball']['intercept_point'] is not None


def test_rng_and_outfield_speed_drive_contact_outcome():
    import random
    from backend.engine.batting_engine import BattingEngine
    from backend.engine.game_engine.fielding_logic import ActiveDefense
    from backend.engine.models.player import Player

    # Tough-play negative-margin dive (97.2 mph, 25 deg, -18 spray): default defense p_catch < 0.50
    # Deterministic rng=None -> clean extra-base hit; injected rng returning < p_catch -> IN_PLAY_OUT;
    # dropped catch -> clean extra-base hit.
    class _FixedRng:
        def __init__(self, val):
            self._val = val

        def random(self):
            return self._val

    default_det = resolve_contact_outcome(97.2, 25.0, -18.0)
    assert default_det['call'] in ('DOUBLE', 'TRIPLE')

    caught = resolve_contact_outcome(97.2, 25.0, -18.0, rng=_FixedRng(0.10))
    assert caught['call'] == 'IN_PLAY_OUT'
    assert caught['batted_ball']['fielding_type'] == 'SLIDING_CATCH'

    dropped = resolve_contact_outcome(97.2, 25.0, -18.0, rng=_FixedRng(0.90))
    assert dropped['call'] in ('DOUBLE', 'TRIPLE')
    assert dropped['batted_ball']['is_clean_hit'] is True

    # Seeded stdlib random.Random produces deterministic identical results
    r1 = resolve_contact_outcome(97.2, 25.0, -18.0, rng=random.Random(42))
    r2 = resolve_contact_outcome(97.2, 25.0, -18.0, rng=random.Random(42))
    assert r1 == r2

    # Speed=95 outfielder converts a gap flyball (84.1, 24.5, -10.0) that a speed=40 outfielder misses
    def _cf_defense(cf_speed: float) -> ActiveDefense:
        players = [
            Player(name=f"Default {pos}", position=pos, ratings={"speed": 65.0, "fielding": 65.0})
            for pos in ("P", "1B", "2B", "3B", "SS", "RF")
        ]
        players.append(Player(name="Slow LF", position="LF", ratings={"speed": 40.0, "fielding": 70.0}))
        players.append(Player(name="Test CF", position="CF", ratings={"speed": cf_speed, "fielding": 70.0}))
        return ActiveDefense.from_lineup(players)

    fast_res = resolve_contact_outcome(84.1, 24.5, -10.0, defense=_cf_defense(95.0))
    slow_res = resolve_contact_outcome(84.1, 24.5, -10.0, defense=_cf_defense(40.0))
    assert fast_res['call'] == 'IN_PLAY_OUT'
    assert fast_res['fielder_name'] == 'CF'
    assert slow_res['call'] == 'SINGLE'
    assert slow_res['fielder_name'] is None
    assert slow_res['batted_ball']['is_clean_hit'] is True

    # Verify BattingEngine forwards self.rng to resolve_contact_outcome
    batter = Player(name="Test Batter", position="DH", ratings={"contact": 70, "power": 70, "speed": 65})
    contact_payload = {'contacted': True, 'exit_velocity_mph': 97.2, 'launch_angle_deg': 25.0, 'spray_angle_deg': -18.0}
    resolve_kwargs = dict(balls=0, strikes=0, outs=0, runners=(False, False, False), situation='EMPTY', actual_zone_name='heart', contact=contact_payload)

    act_catch = BattingEngine(batter=batter, delivery={}, rng=_FixedRng(0.10)).resolve(**resolve_kwargs)
    assert act_catch.call == 'IN_PLAY_OUT'

    act_drop = BattingEngine(batter=batter, delivery={}, rng=_FixedRng(0.90)).resolve(**resolve_kwargs)
    assert act_drop.call in ('DOUBLE', 'TRIPLE')


def test_batting_engine_decouples_fielding_rng_without_perturbing_parent_rng():
    import random
    from backend.engine.batting_engine import BattingEngine, SwingInput
    from backend.engine.batting_engine.contact import derive_fielding_rng

    batter = {
        'id': 1,
        'name': 'Test Batter',
        'handedness': 'R',
        'ratings': {'power': 70.0, 'contact': 70.0, 'vision': 65.0, 'speed': 65.0},
    }

    # derive_fielding_rng returns None/random/test-doubles as-is and derives independent Random for seeded RNG
    assert derive_fielding_rng(None) is None
    assert derive_fielding_rng(random) is random
    sentinel = object()
    assert derive_fielding_rng(sentinel) is sentinel

    parent_rng = random.Random(42)
    expected_next = random.Random(42).random()
    derived = derive_fielding_rng(parent_rng)
    assert derived is not parent_rng
    assert parent_rng.random() == expected_next

    delivery = {
        'selected_pitch': 'Four-Seam Fastball',
        'pitch_category': 'Fastball',
        'velocity_mph': 94.0,
        'horizontal_break_in': -7.0,
        'induced_vertical_break_in': 16.0,
        'realized_x': 0.0,
        'realized_z': 2.5,
        'realized_zone_cat': 'HEART',
        'is_strike': True,
        'pitch_effectiveness': 80.0,
    }
    e1 = BattingEngine(batter, delivery, rng=random.Random(42))
    e2 = BattingEngine(batter, delivery, rng=random.Random(42))
    res1 = e1.resolve(
        balls=0, strikes=0, outs=0, runners=(False, False, False),
        situation='NEUTRAL', actual_zone_name='heart',
    )
    res2 = e2.resolve(
        balls=0, strikes=0, outs=0, runners=(False, False, False),
        situation='NEUTRAL', actual_zone_name='heart',
    )
    assert res1.to_dict() == res2.to_dict()

    # Deterministic SwingInput contact resolves fielding via derived RNG without consuming parent rng.
    probe_rng = random.Random(42)
    ref_rng = random.Random(42)
    swing = SwingInput(aim_x=0.0, aim_y=2.45, timing_offset_ms=0.0, charge=0.8)
    for _ in range(25):
        eng = BattingEngine(batter, delivery, rng=probe_rng)
        out = eng.resolve(
            balls=0, strikes=0, outs=0, runners=(False, False, False),
            situation='NEUTRAL', actual_zone_name='heart', swing_input=swing,
        )
        assert out is not None
    assert probe_rng.random() == ref_rng.random()


def test_derive_fielding_rng_tracks_mt_cursor_across_consecutive_draws_and_pitches():
    import random
    from backend.engine.batting_engine import BattingEngine
    from backend.engine.batting_engine.contact import derive_fielding_rng
    from backend.engine.game_engine import GameEngine
    from backend.engine.models.player import Player

    # 1. Single r.random() steps must yield distinct derived rolls without consuming r draws
    r = random.Random(2026)
    r_ref = random.Random(2026)
    derived_rolls = []
    for _ in range(10):
        derived = derive_fielding_rng(r)
        derived_rolls.append(derived.random())
        assert r.random() == r_ref.random()
    assert len(set(derived_rolls)) == 10

    # 2. gauss() caches state[2] (gauss_next) on odd calls without advancing MT cursor on even calls;
    #    both halves of the Box-Muller pair must still produce distinct derived rolls.
    r_gauss = random.Random(2026)
    gauss_rolls = []
    for _ in range(6):
        gauss_rolls.append(derive_fielding_rng(r_gauss).random())
        r_gauss.gauss(0.0, 1.0)
    assert len(set(gauss_rolls)) == 6

    # 3. Consecutive BattingEngine invocations on a shared Random(2026) produce distinct derived RNGs
    #    after advancing the parent RNG stream.
    shared_rng = random.Random(2026)
    engine_rolls = []
    batter = {'id': 1, 'name': 'Cursor Tester', 'handedness': 'R', 'ratings': {'power': 70, 'contact': 70, 'vision': 65, 'speed': 65}}
    delivery = {'selected_pitch': 'Four-Seam Fastball', 'pitch_category': 'Fastball', 'velocity_mph': 94.0, 'realized_x': 0.0, 'realized_z': 2.5, 'realized_zone_cat': 'HEART', 'is_strike': True, 'pitch_effectiveness': 80.0}
    for _ in range(5):
        eng = BattingEngine(batter, delivery, rng=shared_rng)
        engine_rolls.append(eng._fielding_rng.random())
        shared_rng.random()
    assert len(set(engine_rolls)) == 5

    # 4. Consecutive GameEngine pitches on seed=2026 advance game.rng so derived fielding RNGs differ
    pitcher = Player(
        name="Seed Pitcher",
        position="SP",
        pitch_arsenal=[{"id": "4SFB", "name": "4-Seam Fastball", "category": "Fastball", "velocity": 94}],
    )
    batter = Player(name="Seed Batter", position="CF", ratings={"contact": 70, "power": 70, "speed": 70})
    roster = {"name": "Team", "position_players": [batter], "pitchers": {"starters": [pitcher], "bullpen": []}}
    engine = GameEngine(roster, roster, "Home", "Away", seed=2026)
    engine_derived = []
    for _ in range(4):
        state_before = engine.rng.getstate()
        engine_derived.append(derive_fielding_rng(engine.rng).random())
        assert engine.rng.getstate() == state_before
        engine.throw_pitch(target_zone="heart")
        engine.resolve_pitch()
    assert len(set(engine_derived)) == 4





def test_infield_throw_error_is_scored_as_error():
    from backend.engine.game_engine.fielding_logic import ActiveDefense
    from backend.engine.models.player import Player

    bad_fielders = [
        Player(
            name=f"Bad Arm {pos}",
            position=pos,
            ratings={
                "speed": 65.0,
                "fielding": 85.0,
                "arm_accuracy": 1.0,
                "body_control": 1.0,
                "transfer_speed": 65.0,
                "arm_strength": 65.0,
            },
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense = ActiveDefense.from_lineup(bad_fielders)
    res = resolve_contact_outcome(92.0, 2.0, -18.0, defense=defense)
    assert res is not None
    assert res["call"] == "ERROR"
    assert "error" in res["description"].lower()
    throw = res["batted_ball"]["throw"]
    assert throw is not None
    assert throw["is_error"] is True
    assert throw["error_type"]


def test_grounder_with_runner_on_first_marks_force_play():
    res = resolve_contact_outcome(
        92.0,
        2.0,
        -18.0,
        runners=(True, False, False),
        outs=0,
    )
    assert res is not None
    assert res["call"] in ("IN_PLAY_OUT", "FIELDERS_CHOICE", "DOUBLE_PLAY")
    assert res["batted_ball"]["force_play"] is True
    assert res["batted_ball"]["play_simulation"]["outs_recorded"] >= 1


def test_error_result_taxonomy_maps_are_safe():
    from backend.engine.pitching_engine.pitcher_info.pitch_confidence import (
        calculate_pitch_confidence_delta,
    )
    from backend.engine.pitching_engine.pitcher_info.pitch_effectiveness import (
        calculate_effectiveness_delta,
    )

    for result in ("FIELDERS_CHOICE", "DOUBLE_PLAY", "ERROR"):
        conf_delta, streak = calculate_pitch_confidence_delta(result)
        assert isinstance(conf_delta, (int, float))
        assert streak == 0
        eff_delta = calculate_effectiveness_delta(result)
        assert isinstance(eff_delta, (int, float))


def test_resolve_contact_outcome_and_engine_preserve_optional_spin():
    from backend.engine.batting_engine import BattingEngine

    default_res = resolve_contact_outcome(98.0, 22.0, -10.0)
    zero_res = resolve_contact_outcome(98.0, 22.0, -10.0, backspin_rpm=0.0, sidespin_rpm=0.0)
    spun_res = resolve_contact_outcome(98.0, 22.0, -10.0, backspin_rpm=2450.4, sidespin_rpm=-410.2)

    assert 'backspin_rpm' not in default_res['batted_ball']
    assert 'sidespin_rpm' not in default_res['batted_ball']
    assert zero_res['batted_ball']['backspin_rpm'] == 0.0
    assert zero_res['batted_ball']['sidespin_rpm'] == 0.0
    assert spun_res['batted_ball']['backspin_rpm'] == 2450.4
    assert spun_res['batted_ball']['sidespin_rpm'] == -410.2

    batter = {'id': 1, 'name': 'Test Batter', 'position': 'CF', 'ratings': {'contact': 75, 'power': 75, 'speed': 75}}
    engine = BattingEngine(batter=batter, delivery={'selected_pitch': '4-Seam Fastball', 'velocity_mph': 94.0})
    activity = engine.resolve(
        balls=0, strikes=0, outs=0, runners=(False, False, False),
        situation='NORMAL', actual_zone_name='heart',
        contact={
            'contacted': True,
            'exit_velocity_mph': 101.0,
            'launch_angle_deg': 24.0,
            'spray_angle_deg': 12.0,
            'backspin_rpm': 2100.0,
            'sidespin_rpm': 0.0,
        },
    )
    assert activity.batted_ball['backspin_rpm'] == 2100.0
    assert activity.batted_ball['sidespin_rpm'] == 0.0


def test_wall_hit_stays_live_in_play_while_over_wall_is_hr():
    # 114 mph @ 15 deg @ 42 deg hits below 8.5 ft rail and caroms -> NOT a home run
    wall_hit = resolve_contact_outcome(114.0, 15.0, 42.0, backspin_rpm=1400.0, sidespin_rpm=0.0)
    assert wall_hit is not None
    assert wall_hit['call'] != 'HOME_RUN'
    assert wall_hit['is_in_play'] is True
    assert any(e['type'] == 'WALL_HIT' for e in wall_hit['batted_ball']['events'])

    # 108 mph @ 28 deg @ 25 deg clears 8.5 ft rail -> HOME_RUN
    hr = resolve_contact_outcome(108.0, 28.0, 25.0, backspin_rpm=2200.0, sidespin_rpm=0.0)
    assert hr is not None
    assert hr['call'] == 'HOME_RUN'
    assert any(e['type'] == 'OVER_WALL_HR' for e in hr['batted_ball']['events'])


def test_fair_foul_follows_ball_path_not_final_destination():
    # 1. Low liner lands FAIR beyond 1B bag (~142, 150) then slices/rolls foul to ~(250, 243).
    # Destination is foul, but path touched down fair past the bag -> must be FAIR (in play).
    fair_td_rolls_foul = resolve_contact_outcome(
        105.0, 8.0, 39.0, backspin_rpm=1200.0, sidespin_rpm=2500.0
    )
    assert fair_td_rolls_foul is not None
    assert fair_td_rolls_foul['call'] != 'FOUL'
    assert fair_td_rolls_foul['is_in_play'] is True

    # 2. Fly ball starts inside 45 deg (42 deg) with slice that carries it outside RF foul pole before fence -> FOUL.
    sliced_foul_hr = resolve_contact_outcome(
        108.0, 28.0, 42.0, backspin_rpm=2200.0, sidespin_rpm=900.0
    )
    assert sliced_foul_hr is not None
    assert sliced_foul_hr['call'] == 'FOUL'
    assert sliced_foul_hr['is_in_play'] is False

    # 3. Fly ball starts slightly foul (46 deg) with hook bringing it inside RF foul pole before fence -> HOME_RUN.
    hooked_fair_hr = resolve_contact_outcome(
        108.0, 28.0, 46.0, backspin_rpm=2200.0, sidespin_rpm=-2800.0
    )
    assert hooked_fair_hr is not None
    assert hooked_fair_hr['call'] == 'HOME_RUN'
    assert hooked_fair_hr['is_in_play'] is True

    # 4. Grounder rolling foul BEFORE reaching 1B/3B bag plane remains FOUL.
    early_foul_grounder = resolve_contact_outcome(
        55.0, 2.0, 43.0, backspin_rpm=0.0, sidespin_rpm=2400.0
    )
    assert early_foul_grounder is not None
    assert early_foul_grounder['call'] == 'FOUL'


def test_contact_outcome_forwards_fielding_roles_and_cutoff_within_budget():
    import json
    from backend.engine.game_engine.physics.ball_flight import TRACE_JSON_BUDGET_BYTES

    fly_out = resolve_contact_outcome(95.0, 30.0, 0.0)
    assert fly_out is not None
    fly_trace = fly_out['batted_ball']
    assert fly_trace['fielding_roles']['pursuer'] == 'CF'
    assert fly_trace['fielding_roles']['cutoff'] is not None
    assert fly_trace['throws'][0]['is_cutoff'] is True
    assert 'target_point' in fly_trace['throws'][0]
    assert len(json.dumps(fly_trace)) < TRACE_JSON_BUDGET_BYTES

    dp_res = resolve_contact_outcome(92.0, 2.0, -18.0, runners=(True, False, False), outs=0)
    assert dp_res is not None
    dp_trace = dp_res['batted_ball']
    assert dp_trace['fielding_roles']['pursuer'] == 'SS'
    assert dp_trace['fielding_roles']['covers']['2B']['fielder_id'] == '2B'
    assert dp_trace['throws'][0]['thrower_id'] == 'SS'
    assert dp_trace['throws'][0]['receiver_id'] != 'SS'
    assert len(json.dumps(dp_trace)) < TRACE_JSON_BUDGET_BYTES
