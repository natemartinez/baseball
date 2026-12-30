import pytest
from backend.engine.game_engine.fielding_logic import ActiveDefense
from backend.engine.game_engine.physics.fielder_intercept import (
    solve_continuous_ball_flight,
    solve_defense_intercept,
    generate_bounded_samples,
)
from backend.engine.models.player import Player


def _make_outfield_lineup(cf_ratings=None, lf_ratings=None, rf_ratings=None):
    players = [
        Player(name=f"Default {pos}", position=pos, ratings={"speed": 65.0, "fielding": 65.0})
        for pos in ("P", "1B", "2B", "3B", "SS")
    ]
    players.append(Player(name="Test LF", position="LF", ratings=dict(lf_ratings or {"speed": 65.0, "fielding": 65.0})))
    players.append(Player(name="Test CF", position="CF", ratings=dict(cf_ratings or {"speed": 65.0, "fielding": 65.0})))
    players.append(Player(name="Test RF", position="RF", ratings=dict(rf_ratings or {"speed": 65.0, "fielding": 65.0})))
    return ActiveDefense.from_lineup(players)


def test_continuous_ball_flight_connects_air_flight_to_ground_roll():
    # 95 mph at 15 deg launch: in-air flight hits grass and continues rolling
    motion = solve_continuous_ball_flight(95.0, 15.0, 0.0)
    assert motion["t_hang"] > 0.0
    assert motion["landing_distance_ft"] > 0.0
    assert motion["total_distance_ft"] > motion["landing_distance_ft"]
    assert motion["v_impact_xy"] > 0.0
    # Position at t=0 is at home plate contact height
    pos_0 = motion["position_at_t"](0.0)
    assert pos_0 == (0.0, 3.0)  # (s, z)
    # Position at t_hang is at landing distance at ground z=0
    pos_land = motion["position_at_t"](motion["t_hang"])
    assert pos_land[0] == pytest.approx(motion["landing_distance_ft"], abs=0.5)
    assert pos_land[1] == pytest.approx(0.0, abs=0.1)


def test_routine_fly_ball_intercepted_by_cf():
    # 95 mph, 30 deg launch, 0 spray: routine fly ball to CF
    motion = solve_continuous_ball_flight(95.0, 30.0, 0.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=0.0, defense=defense)
    assert res.fielded is True
    assert res.fielder_id == "CF"
    assert res.fielding_type in ("ROUTINE_FLY_CATCH", "RUNNING_CATCH")
    assert res.intercept_z >= 2.5
    assert 16 <= len(res.samples) <= 48
    assert res.samples[-1][3] == pytest.approx(res.t_intercept, abs=0.01)


def test_line_drive_in_gap_fielded_on_ground():
    # 102 mph, 14 deg launch, -35 spray: shoots left-field gap and rolls into outfield
    motion = solve_continuous_ball_flight(102.0, 14.0, -35.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=-35.0, defense=defense)
    assert res.fielded is True
    assert res.fielder_id == "LF"
    assert res.fielding_type in ("GROUND_SCOOP", "SLIDING_CATCH", "RUNNING_CATCH")
    assert 16 <= len(res.samples) <= 48
    assert res.samples[-1][3] == pytest.approx(res.t_intercept, abs=0.01)


def test_vertical_ceiling_prevents_unphysical_sky_catches():
    # 108 mph, 28 deg launch: passes over SS at z = 35 ft. SS must not catch it.
    motion = solve_continuous_ball_flight(108.0, 28.0, -18.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=-18.0, defense=defense)
    if res.fielded and res.fielder_id == "SS":
        assert res.intercept_z <= 8.5
    # Catch must be at z <= 8.5 ft
    assert res.intercept_z <= 8.5


def test_unfielded_ball_at_wall_clamps_to_fence():
    # Scorcher 112 mph line drive at 12 deg into deep corner gap
    motion = solve_continuous_ball_flight(112.0, 12.0, 38.0)
    # Slow defense that cannot reach the ball
    slow_players = [
        Player(
            name=f"Slow {pos}",
            position=pos,
            ratings={"speed": 10.0, "fielding": 10.0, "range": 10.0, "reaction": 10.0},
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense = ActiveDefense.from_lineup(slow_players)

    res = solve_defense_intercept(motion, spray_deg=38.0, defense=defense)
    assert res.fielded is False
    assert res.fielding_type == "UNFIELDED"
    assert 16 <= len(res.samples) <= 48
    assert res.samples[-1][3] == pytest.approx(res.t_intercept, abs=0.05)


def test_bounded_samples_are_strictly_monotonic():
    motion = solve_continuous_ball_flight(98.0, 22.0, 10.0)
    samples = generate_bounded_samples(motion, spray_deg=10.0, t_end=3.5)
    assert 16 <= len(samples) <= 48
    for i in range(1, len(samples)):
        # t must be strictly increasing
        assert samples[i][3] > samples[i - 1][3]
        # x and y distance from origin must be non-decreasing
        dist_prev = samples[i - 1][0] ** 2 + samples[i - 1][1] ** 2
        dist_curr = samples[i][0] ** 2 + samples[i][1] ** 2
        assert dist_curr >= dist_prev - 1e-3


def test_routine_fly_ball_caught_at_chest_height():
    # 92 mph, 32 deg launch, 0 spray to CF (hang time ~4.6s)
    # CF arrives well in advance (~2.5s) and camps under it.
    motion = solve_continuous_ball_flight(92.0, 32.0, 0.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=0.0, defense=defense)
    assert res.fielded is True
    assert res.fielder_id == "CF"
    assert res.fielding_type == "ROUTINE_FLY_CATCH"
    # Must be caught at standing eye/chest level, NOT near the floor
    assert 4.5 <= res.intercept_z <= 5.5
    assert res.samples[-1][2] == pytest.approx(res.intercept_z, abs=0.1)


def test_ball_sailing_overhead_out_of_glove_range_becomes_uncaught_batted_ball():
    # Hard line drive: 109 mph, 17 deg launch, spray -34 (toward deep LF corner alley)
    # The ball sails over the shortstop's head well above vertical reach.
    # The LF starts at (-122, 268) and cannot get underneath the ball by landing time (~3.26s, ~349 ft).
    # Ball lands on grass uncaught as a clean batted ball, fielded on ground rollout or unfielded.
    motion = solve_continuous_ball_flight(109.0, 17.0, -34.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=-34.0, defense=defense)
    # Must NOT be caught in mid-air above reach!
    if res.fielded:
        # If fielded, it must be on the bounce/roll on the ground
        assert res.intercept_z == 0.0 or res.t_intercept >= motion["t_hang"]
        assert res.fielding_type in ("GROUND_SCOOP", "UNFIELDED")


def test_ratings_driven_gap_hit_drops_for_low_iq_outfielder():
    # Slicing line drive in right-center gap alley: 98 mph, 16 deg launch, 14 deg spray
    motion = solve_continuous_ball_flight(98.0, 16.0, 14.0)

    # 1. Elite CF/RF (IQ 99, Route 99, Range 95, Reaction 95, Fielding 90): reads slice instantly and makes catch
    elite_ratings = {
        "speed": 65.0,
        "fielding": 90.0,
        "baseball_iq": 99.0,
        "reaction": 95.0,
        "route_efficiency": 99.0,
        "range": 95.0,
    }
    elite_defense = _make_outfield_lineup(cf_ratings=elite_ratings, rf_ratings=elite_ratings)

    res_elite = solve_defense_intercept(motion, spray_deg=14.0, defense=elite_defense)
    assert res_elite.fielded is True
    assert res_elite.fielder_id in ("CF", "RF")
    assert res_elite.fielding_type in ("RUNNING_CATCH", "SLIDING_CATCH")
    assert res_elite.intercept_z >= 1.0

    # 2. Below-average outfield (IQ 45, Reaction 45, Route 50, Range 55, Fielding 50): hesitates on jump, ball lands on grass
    slow_ratings = {
        "speed": 65.0,
        "fielding": 50.0,
        "baseball_iq": 45.0,
        "reaction": 45.0,
        "route_efficiency": 50.0,
        "range": 55.0,
    }
    slow_defense = _make_outfield_lineup(cf_ratings=slow_ratings, rf_ratings=slow_ratings)

    res_slow = solve_defense_intercept(motion, spray_deg=14.0, defense=slow_defense)
    # Ball drops untouched in the grass! Fielded on the bounce/roll
    assert res_slow.intercept_z == 0.0 or res_slow.t_intercept >= motion["t_hang"]
    assert res_slow.fielding_type in ("GROUND_SCOOP", "UNFIELDED")


def test_pitcher_mound_reach_and_middle_infield_coverage():
    # 90 mph grounder at -5 deg spray: passes 5.2 ft to the left of the rubber
    # Pitcher cannot reach it; ball rolls past mound into CF at depth (NOT vacuumed 0.5s off the rubber)
    motion_neg5 = solve_continuous_ball_flight(90.0, -2.0, -5.0)
    defense = ActiveDefense.default()
    res_neg5 = solve_defense_intercept(motion_neg5, spray_deg=-5.0, defense=defense)
    assert res_neg5.fielded is True
    assert res_neg5.fielder_id != "P"  # NOT P! Pitcher does not vacuum comebacker
    assert res_neg5.t_intercept > 1.0   # Fielded at depth, not 0.5s off the rubber

    # 90 mph grounder at -18 deg spray: passes right in front of SS (7.3 ft away)
    # SS cleanly fields it with normal athletic movement (within 10 ft)
    motion_neg18 = solve_continuous_ball_flight(90.0, -2.0, -18.0)
    res_neg18 = solve_defense_intercept(motion_neg18, spray_deg=-18.0, defense=defense)
    assert res_neg18.fielded is True
    assert res_neg18.fielder_id == "SS"
    dist_ss = ((res_neg18.intercept_x - res_neg18.fielder_start[0])**2 + (res_neg18.intercept_y - res_neg18.fielder_start[1])**2)**0.5
    assert dist_ss <= 10.0  # Normal athletic reach, not 35 ft superhuman sprint!
    assert res_neg18.s_intercept <= 165.0  # Infield pickup!

    # 90 mph grounder at -15 deg spray: 13.7 ft to the left of SS
    # SS fields with lateral diving reach (<= 16 ft)
    motion_neg15 = solve_continuous_ball_flight(90.0, -2.0, -15.0)
    res_neg15 = solve_defense_intercept(motion_neg15, spray_deg=-15.0, defense=defense)
    assert res_neg15.fielded is True
    assert res_neg15.fielder_id == "SS"
    dist_dive = ((res_neg15.intercept_x - res_neg15.fielder_start[0])**2 + (res_neg15.intercept_y - res_neg15.fielder_start[1])**2)**0.5
    assert dist_dive <= 16.0
    assert res_neg15.s_intercept <= 165.0


def test_gap_alley_flies_drop_for_hits_while_center_stays_out():
    defense = ActiveDefense.default()
    # True LCF gap alley fly (98/25/-18) and deep LF line liner (100/22/-35) drop outside LF reach
    for ev, la, spray in ((98.0, 25.0, -18.0), (100.0, 22.0, -35.0)):
        motion = solve_continuous_ball_flight(ev, la, spray)
        res = solve_defense_intercept(motion, spray_deg=spray, defense=defense)
        assert res.fielding_type in ("GROUND_SCOOP", "UNFIELDED")
        assert res.t_intercept >= motion["t_hang"]

    cf_motion = solve_continuous_ball_flight(88.0, 30.0, 0.0)
    cf_res = solve_defense_intercept(cf_motion, spray_deg=0.0, defense=defense)
    assert cf_res.fielded is True
    assert cf_res.fielder_id == "CF"
    assert cf_res.fielding_type == "ROUTINE_FLY_CATCH"


def test_hard_comebacker_outside_tightened_pitcher_reach_reaches_outfield():
    defense = ActiveDefense.default()
    motion = solve_continuous_ball_flight(92.0, 0.0, -4.3)
    res = solve_defense_intercept(motion, spray_deg=-4.3, defense=defense)
    assert res.fielder_id != "P"
    assert res.s_intercept > 165.0 or res.fielded is False


def test_fielder_reaching_fly_ball_by_landing_never_returns_ground_scoop():
    """
    Whenever a fielder reaches a fly ball (launch >= 10) at or before t_hang
    (including shoestring catches at z < 0.3 ft and retreating catches within reach),
    Section 2 must classify it as an airborne catch — never GROUND_SCOOP.
    """
    defense = ActiveDefense.default()
    airborne_catch_cases = [
        (78.0, 32.0, -4.0),   # Sec 2 z < 0.3 -> previously GROUND_SCOOP
        (70.0, 42.0, -16.0),  # Sec 2 z == 0.0 at t_hang -> previously GROUND_SCOOP
        (90.0, 26.0, -15.0),  # Sec 2 z < 0.3 at t_hang -> previously GROUND_SCOOP
        (92.0, 25.0, -15.0),  # LF reaches 53.7 <= 54.7 at t_hang -> previously blocked by margin<0.20
        (90.0, 24.0, -15.0),  # LF reaches 48.9 <= 49.5 at t_hang -> previously blocked by margin<0.20
        (72.0, 36.0, -16.0),  # High 36-deg popup in front of LF -> must not take blind slice delay
    ]
    for ev, la, sp in airborne_catch_cases:
        motion = solve_continuous_ball_flight(ev, la, sp)
        res = solve_defense_intercept(motion, spray_deg=sp, defense=defense)
        assert res.fielded is True
        assert res.t_intercept <= motion["t_hang"] + 1e-6, (
            f"ev={ev} la={la} sp={sp}: expected airborne intercept <= {motion['t_hang']:.3f}s, "
            f"got {res.t_intercept:.3f}s ({res.fielding_type})"
        )
        assert res.fielding_type in ("SLIDING_CATCH", "RUNNING_CATCH", "ROUTINE_FLY_CATCH"), (
            f"ev={ev} la={la} sp={sp}: got {res.fielding_type!r}"
        )


def test_section3_ground_retrieval_does_not_teleport_fielder_to_landing_spot():
    """
    When no fielder reaches a fly ball by t_hang, Section 3 must continue
    pursuing continuously from t_hang rather than resetting delays and adding +20 ft
    at t_hang + 0.02s. Genuine gap drops (e.g. 91/21/-14, 93.6/21.5/-14,
    84.1/22.5/-13) must not be scooped within 0.05s of landing.
    """
    defense = ActiveDefense.default()
    for ev, la, sp in ((91.0, 21.0, -14.0), (93.6, 21.5, -14.0), (84.1, 22.5, -13.0)):
        motion = solve_continuous_ball_flight(ev, la, sp)
        res = solve_defense_intercept(motion, spray_deg=sp, defense=defense)
        assert res.t_intercept > motion["t_hang"] + 0.06, (
            f"ev={ev} la={la} sp={sp}: Section 3 teleported fielder to {res.t_intercept:.3f}s "
            f"(only {res.t_intercept - motion['t_hang']:+.3f}s after t_hang={motion['t_hang']:.3f}s)"
        )
        assert res.fielding_type in ("GROUND_SCOOP", "UNFIELDED")


def test_build_air_to_ground_flight_connects_air_motion_and_clamps_fence():
    from backend.engine.game_engine.physics.ball_flight import (
        EVENT_OVER_WALL_HR,
        EVENT_REST,
        EVENT_TOUCHDOWN,
        EVENT_WALL_HIT,
        fence_distance_for_spray,
    )

    flight = solve_continuous_ball_flight(95.0, 15.0, 0.0, contact_height_ft=3.0)
    assert flight["t_total"] > flight["t_hang"] > 0.0
    assert flight["total_distance_ft"] > flight["landing_distance_ft"]
    assert any(e.event_type == EVENT_TOUCHDOWN for e in flight["events"])
    assert flight["events"][-1].event_type == EVENT_REST

    # Boundary continuity at t == t_hang and immediate post-landing rollout
    s_hang, z_hang = flight["position_at_t"](flight["t_hang"])
    assert (s_hang, z_hang) == pytest.approx((flight["landing_distance_ft"], 0.0), abs=0.2)
    s_roll, z_roll = flight["position_at_t"](flight["t_hang"] + 0.02)
    assert s_roll >= s_hang
    assert z_roll >= 0.0

    # Deep liner into corner hits the wall and rebounds inward (never penetrates past fence)
    wall_flight = solve_continuous_ball_flight(114.0, 15.0, 42.0, backspin_rpm=1400.0)
    fence = fence_distance_for_spray(42.0)
    assert any(e.event_type == EVENT_WALL_HIT for e in wall_flight["events"])
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        t_probe = wall_flight["t_hang"] + frac * (wall_flight["t_total"] - wall_flight["t_hang"])
        s_probe, z_probe = wall_flight["position_at_t"](t_probe)
        assert s_probe <= fence + 0.2
        assert z_probe >= 0.0

    # Deep fly ball clearing the wall emits OVER_WALL_HR and clears the fence
    deep = solve_continuous_ball_flight(115.0, 28.0, 45.0, contact_height_ft=3.0)
    assert any(e.event_type == EVENT_OVER_WALL_HR for e in deep["events"])
    assert deep["landing_distance_ft"] > fence
    s_end, z_end = deep["position_at_t"](deep["t_total"])
    assert s_end > fence
    assert z_end == pytest.approx(0.0, abs=0.05)


def test_speed_only_difference_drives_outfield_gap_catch():
    # Gap ball ~74 ft from CF: speed=95, fielding=70 catches it without manual range;
    # speed=40, fielding=70 misses in the air and retrieves on the turf.
    motion = solve_continuous_ball_flight(84.1, 24.5, -10.0)
    fast_defense = _make_outfield_lineup(
        cf_ratings={"speed": 95.0, "fielding": 70.0},
        lf_ratings={"speed": 40.0, "fielding": 70.0},
    )
    slow_defense = _make_outfield_lineup(
        cf_ratings={"speed": 40.0, "fielding": 70.0},
        lf_ratings={"speed": 40.0, "fielding": 70.0},
    )

    res_fast = solve_defense_intercept(motion, spray_deg=-10.0, defense=fast_defense)
    res_slow = solve_defense_intercept(motion, spray_deg=-10.0, defense=slow_defense)

    assert res_fast.fielded is True
    assert res_fast.fielder_id == "CF"
    assert res_fast.fielding_type in ("RUNNING_CATCH", "SLIDING_CATCH")
    assert res_fast.t_intercept <= motion["t_hang"] + 1e-6

    assert res_slow.fielding_type in ("GROUND_SCOOP", "UNFIELDED")
    assert res_slow.t_intercept >= motion["t_hang"]


def test_rng_and_fielding_drive_tough_play_conversion_and_drop_lockout():
    class _CountingRng:
        def __init__(self, values):
            self._values = iter(values)
            self.calls = 0

        def random(self):
            self.calls += 1
            return next(self._values, 0.99)

    # 97.2 mph, 25 deg, -18 spray: negative-margin SLIDING_CATCH candidate for LF.
    # Default fielding=65 has negative-margin dive p_catch < 0.50 deterministic cutoff.
    dive_motion = solve_continuous_ball_flight(97.2, 25.0, -18.0)
    default_defense = ActiveDefense.default()

    # Deterministic rng=None -> fails 0.46 < 0.50, locks out LF, and drops with >= 0.35s pause.
    res_det_drop = solve_defense_intercept(dive_motion, spray_deg=-18.0, defense=default_defense, rng=None)
    assert res_det_drop.fielding_type in ("GROUND_SCOOP", "UNFIELDED")
    assert res_det_drop.t_intercept >= dive_motion["t_hang"] + 0.35

    # Gold-glove fielding=85 (isolating fielding glove skill with neutral 65 movement/read ratings)
    # -> negative-margin dive p_catch = 0.54 >= 0.50 converts deterministically when rng=None.
    elite_defense = _make_outfield_lineup(
        lf_ratings={
            "speed": 65.0,
            "fielding": 85.0,
            "reaction": 65.0,
            "route_efficiency": 65.0,
            "range": 65.0,
            "baseball_iq": 65.0,
        }
    )
    res_elite_convert = solve_defense_intercept(dive_motion, spray_deg=-18.0, defense=elite_defense, rng=None)
    assert res_elite_convert.fielded is True
    assert res_elite_convert.fielder_id == "LF"
    assert res_elite_convert.fielding_type == "SLIDING_CATCH"

    # Seeded/injected rng < 0.46 converts default defense; rng >= 0.54 forces single-roll drop + lockout.
    rng_convert = _CountingRng([0.20])
    res_rng_convert = solve_defense_intercept(dive_motion, spray_deg=-18.0, defense=default_defense, rng=rng_convert)
    assert res_rng_convert.fielded is True
    assert res_rng_convert.fielding_type == "SLIDING_CATCH"
    assert rng_convert.calls == 1

    rng_miss = _CountingRng([0.90])
    res_rng_miss = solve_defense_intercept(dive_motion, spray_deg=-18.0, defense=elite_defense, rng=rng_miss)
    assert res_rng_miss.fielding_type in ("GROUND_SCOOP", "UNFIELDED")
    assert res_rng_miss.t_intercept >= dive_motion["t_hang"] + 0.35
    assert rng_miss.calls == 1  # No per-tick re-rolling after missed airborne attempt

    # WALL_LEAP conversion vs miss + lockout on deep shot at CF fence (109 mph, 28 deg, 0 spray)
    wall_motion = solve_continuous_ball_flight(109.0, 28.0, 0.0)
    rng_wall_catch = _CountingRng([0.10])
    res_wall_catch = solve_defense_intercept(wall_motion, spray_deg=0.0, defense=default_defense, rng=rng_wall_catch)
    assert res_wall_catch.fielded is True
    assert res_wall_catch.fielder_id == "CF"
    assert res_wall_catch.fielding_type == "WALL_LEAP"
    assert rng_wall_catch.calls == 1

    rng_wall_miss = _CountingRng([0.95])
    res_wall_miss = solve_defense_intercept(wall_motion, spray_deg=0.0, defense=default_defense, rng=rng_wall_miss)
    assert res_wall_miss.fielding_type in ("GROUND_SCOOP", "UNFIELDED")
    assert rng_wall_miss.calls == 1

    # Positive-margin WALL_LEAP (0.0 <= eff_margin <= 0.10 at 6.5 <= z <= 10.5) must classify as WALL_LEAP,
    # not be shadowed into a standing RUNNING_CATCH / ROUTINE_FLY_CATCH.
    pos_wall_defense = _make_outfield_lineup(cf_ratings={"speed": 70.0, "fielding": 65.0})
    res_pos_wall = solve_defense_intercept(wall_motion, spray_deg=0.0, defense=pos_wall_defense, rng=None)
    assert res_pos_wall.fielded is True
    assert res_pos_wall.fielder_id == "CF"
    assert res_pos_wall.fielding_type == "WALL_LEAP"
    assert 6.5 <= res_pos_wall.intercept_z <= 10.5

    # Early-arriving fast outfielder (eff_margin > 0.10 at wall height) must also convert WALL_LEAP (no dead zone).
    fast_wall_defense = _make_outfield_lineup(cf_ratings={"speed": 95.0, "fielding": 65.0})
    res_fast_wall = solve_defense_intercept(wall_motion, spray_deg=0.0, defense=fast_wall_defense, rng=None)
    assert res_fast_wall.fielded is True
    assert res_fast_wall.fielder_id == "CF"
    assert res_fast_wall.fielding_type == "WALL_LEAP"
    assert 6.5 <= res_fast_wall.intercept_z <= 10.5


def test_unfielded_populates_nearest_outfielder_chaser_and_chase_speed():
    motion = solve_continuous_ball_flight(112.0, 12.0, 38.0)
    slow_players = [
        Player(name=f"Slow {pos}", position=pos, ratings={"speed": 10.0, "fielding": 10.0})
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF")
    ]
    slow_players.append(Player(name="Chaser RF", position="RF", ratings={"speed": 20.0, "fielding": 10.0}))
    defense = ActiveDefense.from_lineup(slow_players)
    rf_state = defense.get_fielder("RF")

    res = solve_defense_intercept(motion, spray_deg=38.0, defense=defense)
    assert res.fielded is False
    assert res.fielding_type == "UNFIELDED"
    assert res.fielder_id == "RF"
    assert res.fielder_name == "Chaser RF"
    assert res.fielder_start == (rf_state.x, rf_state.y)
    assert res.intercept_x > 0.0
    assert res.intercept_y > 0.0
    assert res.chase_speed_fps == pytest.approx(rf_state.sprint_speed_fps, abs=0.05)


def test_pre_reaction_airborne_reach_is_reflex_only():
    from backend.engine.game_engine.physics.fielder_intercept import _compute_airborne_pursuit_reach

    defense = _make_outfield_lineup(cf_ratings={"speed": 80.0, "fielding": 80.0, "reaction": 80.0})
    cf = defense.get_fielder("CF")

    r_at_launch, _, t_delay = _compute_airborne_pursuit_reach(
        cf, t=0.0, y=cf.y, spray_deg=0.0, launch=28.0, d_total=320.0, s=cf.y, fence_dist=400.0
    )
    r_mid_react, _, _ = _compute_airborne_pursuit_reach(
        cf, t=t_delay * 0.5, y=cf.y, spray_deg=0.0, launch=28.0, d_total=320.0, s=cf.y, fence_dist=400.0
    )
    r_after_react, _, _ = _compute_airborne_pursuit_reach(
        cf, t=t_delay, y=cf.y, spray_deg=0.0, launch=28.0, d_total=320.0, s=cf.y, fence_dist=400.0
    )

    assert r_at_launch < cf.glove_radius_ft
    assert r_at_launch < r_mid_react < r_after_react
    assert r_after_react == pytest.approx(cf.glove_radius_ft, abs=1e-6)


def test_airborne_intercept_locks_earliest_tick_without_fallback_override():
    import inspect
    from backend.engine.game_engine.physics import fielder_intercept

    src = inspect.getsource(fielder_intercept.solve_defense_intercept)
    assert 'for pass_mode in ("standing", "fallback")' not in src


def test_hard_corner_grounder_gets_past_third_base_with_angled_pursuit():
    import math

    defense = ActiveDefense.default()
    # 110 mph grounder -28 deg in 5-6 hole gets past 3B (previously vacuumed by static reach_radius+5)
    motion_hole = solve_continuous_ball_flight(110.0, -4.0, -28.0)
    res_hole = solve_defense_intercept(motion_hole, spray_deg=-28.0, defense=defense)
    assert res_hole.fielder_id != "3B" or res_hole.s_intercept > 165.0

    # When 3B ranges laterally for a -31 deg grounder, route angles deeper than perpendicular s_closest
    f_3b = defense.get_fielder("3B")
    phi = math.radians(-31.0)
    s_closest = f_3b.x * math.sin(phi) + f_3b.y * math.cos(phi)
    motion_3b = solve_continuous_ball_flight(110.0, -4.0, -31.0)
    res_3b = solve_defense_intercept(motion_3b, spray_deg=-31.0, defense=defense)
    assert res_3b.fielder_id == "3B"
    assert res_3b.s_intercept >= s_closest - 4.0


def test_responsibility_zones_scope_fielder_eligibility_without_forcing_catches():
    defense = ActiveDefense.default()
    # Grounder past P's mound reach at -5 deg goes past P's zone depth (y>110) and is not fielded by P
    motion_mid = solve_continuous_ball_flight(90.0, -2.0, -5.0)
    res_mid = solve_defense_intercept(motion_mid, spray_deg=-5.0, defense=defense)
    assert res_mid.fielder_id != "P"

    # Fly ball in deep right field (x > 40, y > 115) is scoped to RF, never LF
    motion_rf = solve_continuous_ball_flight(90.0, 32.0, 26.0)
    res_rf = solve_defense_intercept(motion_rf, spray_deg=26.0, defense=defense)
    assert res_rf.fielder_id == "RF"

    # Line drive in deep left-center gap (104 mph, 16 deg, -14 deg) still drops for hit (designation != catch success)
    motion_gap = solve_continuous_ball_flight(104.0, 16.0, -14.0)
    res_gap = solve_defense_intercept(motion_gap, spray_deg=-14.0, defense=defense)
    assert res_gap.fielding_type in ("GROUND_SCOOP", "UNFIELDED")


def test_pop_fly_in_pitcher_catcher_zone_is_caught():
    defense = ActiveDefense.default()
    # High pop-up into pitcher-catcher zone (y ~ 44 ft, inside P [25..80] and C [-30..50])
    motion_pop = solve_continuous_ball_flight(50.0, 76.0, 0.0)
    res_pop = solve_defense_intercept(motion_pop, spray_deg=0.0, defense=defense)
    assert res_pop.fielded is True
    assert res_pop.fielder_id in ("P", "1B", "3B")
    assert res_pop.fielding_type in ("ROUTINE_FLY_CATCH", "RUNNING_CATCH")

    # Pop-up landing behind the mound (0, 89.2) is outside P's tightened zone (y_max=80) -> 2B/SS take it
    motion_behind_mound = solve_continuous_ball_flight(58.0, 68.0, 0.0)
    res_behind = solve_defense_intercept(motion_behind_mound, spray_deg=0.0, defense=defense)
    assert res_behind.fielded is True
    assert res_behind.fielder_id in ("2B", "SS")
    assert res_behind.fielding_type in ("ROUTINE_FLY_CATCH", "RUNNING_CATCH")


def test_hard_grounders_toward_pitcher_zone_are_uncatchable_by_pitcher():
    elite_pitcher_lineup = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={"speed": 100.0, "fielding": 100.0, "reaction": 100.0, "range": 100.0},
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense = ActiveDefense.from_lineup(elite_pitcher_lineup)
    for ev in (85.0, 95.0, 110.0):
        motion = solve_continuous_ball_flight(ev, -5.0, 0.0)
        res = solve_defense_intercept(motion, spray_deg=0.0, defense=defense)
        assert res.fielder_id != "P", f"Expected P never to catch hard grounder ({ev} mph), got P"


def test_infield_pop_fly_in_2b_zone_never_poached_by_1b_outside_1b_boundary():
    defense = ActiveDefense.default()
    # Pop flies in 2B's zone ([0, 65] x [65, 155]) strictly outside 1B's zone ([15, 90] x [35, 120])
    for ev, la, spray in ((60.0, 60.0, 15.0), (60.0, 55.0, 15.0)):
        motion = solve_continuous_ball_flight(ev, la, spray)
        res = solve_defense_intercept(motion, spray_deg=spray, defense=defense)
        assert res.fielded is True
        assert res.fielder_id != "1B", (
            f"1B stepped outside its zone to ({res.intercept_x:.1f}, {res.intercept_y:.1f}) "
            f"on pop fly ({ev} mph, {la} deg, {spray} deg)"
        )


def test_compute_directional_modifiers_matches_statcast_cones():
    from backend.engine.game_engine.physics.fielder_intercept import compute_directional_modifiers

    speed_in, delay_in, angle_in = compute_directional_modifiers((0.0, 335.0), (0.0, 280.0))
    assert speed_in == 1.0
    assert delay_in == 0.0
    assert angle_in < 1.0

    speed_lat, delay_lat, angle_lat = compute_directional_modifiers((0.0, 335.0), (60.0, 335.0))
    assert speed_lat == 0.97
    assert delay_lat == 0.03
    assert abs(angle_lat - 90.0) < 1.0

    speed_back, delay_back, angle_back = compute_directional_modifiers((0.0, 335.0), (0.0, 405.0))
    assert speed_back == 0.86
    assert delay_back == 0.08
    assert angle_back >= 179.0


def test_intercept_result_emits_aligned_pursuit_telemetry():
    defense = ActiveDefense.default()
    # Deep fly straight back over CF (96 mph, 29 deg, 0 deg)
    motion = solve_continuous_ball_flight(96.0, 29.0, 0.0)
    res = solve_defense_intercept(motion, spray_deg=0.0, defense=defense)
    assert res.fielded is True
    assert res.fielder_id == "CF"
    assert res.reaction_delay_s is not None and res.reaction_delay_s > 0.0
    assert res.direction_angle_deg is not None and res.direction_angle_deg >= 150.0
    cf = defense.get_fielder("CF")
    assert res.chase_speed_fps < cf.sprint_speed_fps


def test_average_infielder_takes_stricter_lateral_or_deep_angle_on_hard_grounder():
    import math

    defense = ActiveDefense.default()
    f_ss = defense.get_fielder("SS")
    spray = -12.0
    phi = math.radians(spray)
    s_closest = f_ss.x * math.sin(phi) + f_ss.y * math.cos(phi)

    motion = solve_continuous_ball_flight(92.0, -4.0, spray)
    res = solve_defense_intercept(motion, spray_deg=spray, defense=defense)
    assert res.fielded is True
    assert res.fielder_id == "SS"
    assert res.s_intercept >= s_closest, (
        f"Expected average SS to take lateral/deep angle (s >= {s_closest:.1f}), got {res.s_intercept:.1f}"
    )


def test_gold_glove_infielder_cuts_off_grounder_shallower_than_mediocre_infielder():
    def _make_defense(skill: float) -> ActiveDefense:
        lineup = [
            Player(
                name=f"{pos}",
                position=pos,
                ratings={
                    "speed": 65.0,
                    "range": 65.0,
                    "fielding": skill if pos == "SS" else 65.0,
                    "reaction": skill if pos == "SS" else 65.0,
                    "baseball_iq": skill if pos == "SS" else 65.0,
                },
            )
            for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
        ]
        return ActiveDefense.from_lineup(lineup)

    spray = -12.0
    motion = solve_continuous_ball_flight(92.0, -4.0, spray)
    res_gg = solve_defense_intercept(motion, spray_deg=spray, defense=_make_defense(95.0))
    res_med = solve_defense_intercept(motion, spray_deg=spray, defense=_make_defense(40.0))

    assert res_gg.fielded is True and res_gg.fielder_id == "SS"
    assert res_med.fielded is True and res_med.fielder_id == "SS"
    assert res_gg.s_intercept < res_med.s_intercept, (
        f"Expected Gold Glove SS ({res_gg.s_intercept:.1f}) to cut off grounder "
        f"shallower than mediocre SS ({res_med.s_intercept:.1f})"
    )


def test_spray_behind_plate_and_wall_carom_samples_not_clamped():
    import math

    # Spray > 80 deg must preserve negative y behind home plate (no [-80, 80] clamp)
    motion_back = solve_continuous_ball_flight(70.0, 65.0, -165.0)
    samples_back = generate_bounded_samples(motion_back, -165.0, motion_back["t_total"])
    assert samples_back[-1][1] < -5.0
    assert 16 <= len(samples_back) <= 48

    # Wall carom must allow decreasing radial distance after WALL_HIT while timestamps stay monotonic
    motion_wall = solve_continuous_ball_flight(114.0, 15.0, 42.0, backspin_rpm=1400.0)
    samples_wall = generate_bounded_samples(motion_wall, 42.0, motion_wall["t_total"])
    radii = [math.hypot(pt[0], pt[1]) for pt in samples_wall]
    assert max(radii) > radii[-1] + 5.0
    assert all(samples_wall[i][3] >= samples_wall[i - 1][3] for i in range(1, len(samples_wall)))


def test_sidespin_curved_ball_pursuit_uses_3d_coordinates():
    # Straight-ahead spray=0 with heavy RF sidespin curves well off the y-axis
    motion = solve_continuous_ball_flight(100.0, 22.0, 0.0, backspin_rpm=1600.0, sidespin_rpm=2200.0)
    defense = ActiveDefense.default()
    res = solve_defense_intercept(motion, spray_deg=0.0, defense=defense)
    assert res.fielded is True
    assert res.intercept_x > 10.0


def test_post_wall_carom_pursuit_and_unfielded_rest():
    import math
    from backend.engine.game_engine.physics.ball_flight import fence_distance_for_spray

    motion = solve_continuous_ball_flight(114.0, 15.0, 42.0, backspin_rpm=1400.0)
    slow_players = [
        Player(
            name=f"Slow {pos}",
            position=pos,
            ratings={"speed": 10.0, "fielding": 10.0, "range": 10.0, "reaction": 10.0},
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    res = solve_defense_intercept(motion, spray_deg=42.0, defense=ActiveDefense.from_lineup(slow_players))
    assert res.fielded is False
    assert math.hypot(res.intercept_x, res.intercept_y) < fence_distance_for_spray(42.0) - 2.0


def test_failed_catch_deflection_uses_zero_extra_rng():
    from backend.engine.game_engine.physics.ball_flight import EVENT_DEFLECT

    class _CountingRng:
        def __init__(self, values):
            self._values = iter(values)
            self.calls = 0

        def random(self):
            self.calls += 1
            return next(self._values, 0.99)

    motion = solve_continuous_ball_flight(95.0, 30.0, 0.0, backspin_rpm=2000.0)
    rng = _CountingRng([0.999])
    res = solve_defense_intercept(motion, spray_deg=0.0, defense=ActiveDefense.default(), rng=rng)
    assert rng.calls == 1
    assert any(e.event_type == EVENT_DEFLECT for e in res.events)
    assert res.t_intercept >= motion["t_hang"] + 0.35


def test_cf_calls_off_lf_in_overlap_wedge_when_both_reach_else_lf_covers():
    # Ball in -18 deg overlap wedge at ~314 ft: both default LF (50.1/90.6) and CF (104.2/106.8) reach, CF calls off LF
    defense = ActiveDefense.default()
    motion_overlap = solve_continuous_ball_flight(88.0, 34.0, -18.0)
    res_overlap = solve_defense_intercept(motion_overlap, spray_deg=-18.0, defense=defense)
    assert res_overlap.fielded is True
    assert res_overlap.fielder_id == "CF"

    # When CF is positioned deep (NO_DOUBLES) and slow, LF still catches/retrieves in the overlap wedge
    slow_cf_lineup = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={"speed": 20.0 if pos == "CF" else 85.0, "fielding": 50.0 if pos == "CF" else 85.0},
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    deep_defense = ActiveDefense.from_lineup(slow_cf_lineup, defense_override="NO_DOUBLES")
    motion_shallow_lcf = solve_continuous_ball_flight(80.0, 29.0, -19.0)
    res_lf_cover = solve_defense_intercept(motion_shallow_lcf, spray_deg=-19.0, defense=deep_defense)
    assert res_lf_cover.fielded is True
    assert res_lf_cover.fielder_id == "LF"


def test_outfielder_calls_off_infielder_on_shallow_blooper_and_infielder_can_fallback():
    defense = ActiveDefense.default()
    # Pop-up at (41.7, 167.3) near 2B/CF/RF overlap
    motion_bloop = solve_continuous_ball_flight(68.0, 56.0, 14.0)
    res = solve_defense_intercept(motion_bloop, spray_deg=14.0, defense=defense)
    assert res.fielded is True
    assert res.fielder_id in ("2B", "CF", "RF")

    # Shallow right-field blooper where both RF (in-zone, tier 0) and 2B (margin, tier 1) reach: RF calls off 2B
    motion_overlap_rf = solve_continuous_ball_flight(72.0, 56.0, 22.0)
    capable_rf_lineup = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={
                "speed": 20.0 if pos == "CF" else 85.0,
                "fielding": 85.0,
            },
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    res_rf = solve_defense_intercept(
        motion_overlap_rf, spray_deg=22.0, defense=ActiveDefense.from_lineup(capable_rf_lineup)
    )
    assert res_rf.fielded is True
    assert res_rf.fielder_id == "RF"
    assert res_rf.fielding_type == "RUNNING_CATCH"

    # When RF and CF are slow, 2B falls back and catches it cleanly
    slow_of_lineup = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={
                "speed": 20.0 if pos in ("CF", "RF") else 85.0,
                "fielding": 50.0 if pos in ("CF", "RF") else 85.0,
            },
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    slow_of_defense = ActiveDefense.from_lineup(slow_of_lineup)
    res_2b_fallback = solve_defense_intercept(motion_overlap_rf, spray_deg=22.0, defense=slow_of_defense)
    assert res_2b_fallback.fielded is True
    assert res_2b_fallback.fielder_id == "2B"
    assert res_2b_fallback.fielding_type == "ROUTINE_FLY_CATCH"


def test_evaluate_airborne_tick_uses_active_defense_catcher():
    from backend.engine.game_engine.physics.fielder_intercept import _evaluate_airborne_tick

    lineup = [
        Player(
            name="Gold Catcher" if pos == "C" else f"Player {pos}",
            position=pos,
            ratings={
                "speed": 90.0 if pos == "C" else 20.0,
                "fielding": 95.0 if pos == "C" else 50.0,
                "range": 90.0 if pos == "C" else 20.0,
                "reaction": 95.0 if pos == "C" else 20.0,
            },
        )
        for pos in ("C", "P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense_with_c = ActiveDefense.from_lineup(lineup)
    standing, _ = _evaluate_airborne_tick(
        defense=defense_with_c,
        missed_fielders=set(),
        t=2.5,
        s=5.0,
        z=4.0,
        x=0.0,
        y=-5.0,
        is_descending=True,
        is_routine_trajectory=True,
        spray_deg=180.0,
        launch=70.0,
        d_total=10.0,
        fence_dist=60.0,
    )
    c_candidates = [c for c in standing if c[1].position_id == "C"]
    assert len(c_candidates) == 1
    assert c_candidates[0][1].player.name == "Gold Catcher"

    # Fallback to synthesized catcher only when defense.catcher is None
    defense_no_c = ActiveDefense.from_lineup(lineup)
    defense_no_c.catcher = None
    standing_no_c, _ = _evaluate_airborne_tick(
        defense=defense_no_c,
        missed_fielders=set(),
        t=2.5,
        s=5.0,
        z=4.0,
        x=0.0,
        y=-5.0,
        is_descending=True,
        is_routine_trajectory=True,
        spray_deg=180.0,
        launch=70.0,
        d_total=10.0,
        fence_dist=60.0,
    )
    c_fallback = [c for c in standing_no_c if c[1].position_id == "C"]
    assert len(c_fallback) == 1
    assert c_fallback[0][1].player.name == "Catcher"


def test_unrestricted_fallback_allows_out_of_zone_fielder_to_cover():
    # Ball at ~(-45, 255), spray=-10 deg: strictly outside LF's zone even with margin_ft=15.0
    motion = solve_continuous_ball_flight(80.0, 32.0, -10.0)
    lineup = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={
                "speed": 99.0 if pos == "LF" else 10.0,
                "fielding": 95.0 if pos == "LF" else 30.0,
                "range": 99.0 if pos == "LF" else 10.0,
                "reaction": 95.0 if pos == "LF" else 20.0,
                "route_efficiency": 99.0 if pos == "LF" else 20.0,
            },
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense_slow_cf = ActiveDefense.from_lineup(lineup)
    res_lf = solve_defense_intercept(motion, spray_deg=-10.0, defense=defense_slow_cf)
    assert res_lf.fielded is True
    assert res_lf.fielder_id == "LF"

    # When CF is capable, primary in-zone CF takes priority over fast out-of-zone LF
    lineup_capable_cf = [
        Player(
            name=f"Player {pos}",
            position=pos,
            ratings={
                "speed": 99.0 if pos == "LF" else (85.0 if pos == "CF" else 10.0),
                "fielding": 95.0 if pos == "LF" else (85.0 if pos == "CF" else 30.0),
                "range": 99.0 if pos == "LF" else (85.0 if pos == "CF" else 10.0),
                "reaction": 95.0 if pos == "LF" else (85.0 if pos == "CF" else 20.0),
                "route_efficiency": 99.0 if pos == "LF" else (85.0 if pos == "CF" else 20.0),
            },
        )
        for pos in ("P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense_capable_cf = ActiveDefense.from_lineup(lineup_capable_cf)
    res_cf = solve_defense_intercept(motion, spray_deg=-10.0, defense=defense_capable_cf)
    assert res_cf.fielded is True
    assert res_cf.fielder_id == "CF"


def test_priority_rank_orders_tiers_and_hierarchy():
    from backend.engine.game_engine.physics.fielder_intercept import _priority_rank

    defense = ActiveDefense.default()
    cf = defense.get_fielder("CF")
    lf = defense.get_fielder("LF")
    ss = defense.get_fielder("SS")
    p = defense.get_fielder("P")
    c = defense.get_fielder("C")
    f_2b = defense.get_fielder("2B")
    rf = defense.get_fielder("RF")

    # Airborne inside CF/LF overlap (-100, 300): both tier 0, CF (0) < LF (1)
    assert _priority_rank(cf, -100.0, 300.0, 5.0, 316.2, is_ground_ball=False, margin_ft=15.0)[:2] == (0, 0)
    assert _priority_rank(lf, -100.0, 300.0, 5.0, 316.2, is_ground_ball=False, margin_ft=15.0)[:2] == (0, 1)

    # Tier 0 infielder beats tier 1 outfielder even though CF has lower hierarchy rank
    assert _priority_rank(f_2b, 40.0, 140.0, 5.0, 145.6, is_ground_ball=False, margin_ft=15.0) < _priority_rank(
        cf, 40.0, 140.0, 5.0, 145.6, is_ground_ball=False, margin_ft=15.0
    )
    # Tier 1 outfielder beats tier 2 out-of-zone fielder
    assert _priority_rank(cf, 40.0, 140.0, 5.0, 145.6, is_ground_ball=False, margin_ft=15.0)[:2] == (1, 0)
    assert _priority_rank(lf, 40.0, 140.0, 5.0, 145.6, is_ground_ball=False, margin_ft=15.0)[:2] == (2, 1)

    assert _priority_rank(c, 0.0, 10.0, 5.0, 10.0, is_ground_ball=False, margin_ft=15.0)[:2] == (0, 2)
    assert _priority_rank(c, 0.0, 30.0, 5.0, 30.0, is_ground_ball=False, margin_ft=15.0)[:2] == (0, 4)
    assert _priority_rank(p, 0.0, 30.0, 5.0, 30.0, is_ground_ball=False, margin_ft=15.0)[:2] == (0, 3)

    # Ground ball s <= 165.0: infielders (0) < P (1) < C (2) < OF (3)
    assert _priority_rank(ss, -20.0, 100.0, 0.0, 102.0, is_ground_ball=True, margin_ft=8.0)[:2] == (0, 0)
    assert _priority_rank(p, 0.0, 60.0, 0.0, 60.0, is_ground_ball=True, margin_ft=8.0)[:2] == (0, 1)
    assert _priority_rank(c, 0.0, 10.0, 0.0, 10.0, is_ground_ball=True, margin_ft=8.0)[:2] == (0, 2)
    assert _priority_rank(lf, -80.0, 140.0, 0.0, 161.2, is_ground_ball=True, margin_ft=8.0)[:2] == (0, 3)

    # Ground ball s > 165.0: CF (0) < LF/RF (1) < infielders (2)
    assert _priority_rank(cf, 0.0, 200.0, 0.0, 200.0, is_ground_ball=True, margin_ft=25.0)[:2] == (0, 0)
    assert _priority_rank(rf, 100.0, 200.0, 0.0, 223.6, is_ground_ball=True, margin_ft=25.0)[:2] == (0, 1)
    assert _priority_rank(f_2b, 50.0, 165.0, 0.0, 172.4, is_ground_ball=True, margin_ft=25.0)[0] == 1
    assert _priority_rank(f_2b, 50.0, 165.0, 0.0, 172.4, is_ground_ball=True, margin_ft=25.0)[1] == 2


def test_slowed_infield_grounder_recovered_by_infielder_not_outfielder():
    defense = ActiveDefense.default()
    motion = solve_continuous_ball_flight(45.0, -13.0, 9.8)
    res = solve_defense_intercept(motion, spray_deg=9.8, defense=defense)
    assert res.fielded is True
    assert res.fielder_id in ("P", "1B", "2B", "3B", "SS"), (
        f"Expected infielder to recover slowed infield grounder, got {res.fielder_id} at "
        f"({res.intercept_x:.1f}, {res.intercept_y:.1f})"
    )



