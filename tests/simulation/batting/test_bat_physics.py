import math
import subprocess
import sys
from backend.engine.batting_engine.bat import (
    Bat,
    BatSpec,
    PitchPath,
    SwingInput,
    build_pitch_path,
    pitch_point_at,
    pitch_velocity_at,
)
from backend.engine.batting_engine.batter_info import BatterInstanceManager
from backend.engine.pitch_break_power import (
    delivery_break_power,
    normalize_break_power,
    resolve_break_power,
)


def _ratings(power=60.0, contact=60.0, vision=60.0, hand="R", zones=None, pitcher_hand="R"):
    return BatterInstanceManager.get_adjusted_ratings(
        {
            "id": 1,
            "name": "Test Batter",
            "handedness": hand,
            "ratings": {"power": power, "contact": contact, "vision": vision, "speed": 60.0},
            "zone_xwoba": zones or {},
        },
        pitcher_hand=pitcher_hand,
    )


def _delivery(x=0.0, z=2.5, velo=93.0, hb=0.0, ivb=10.0, eff=80.0):
    return {
        "selected_pitch": "4-Seam Fastball",
        "pitch_category": "Fastball",
        "velocity_mph": velo,
        "release_speed_mph": velo,
        "horizontal_break_in": hb,
        "induced_vertical_break_in": ivb,
        "realized_x": x,
        "realized_z": z,
        "realized_zone_cat": "HEART",
        "is_strike": True,
        "pitch_effectiveness": eff,
    }


def test_bat_spec_scales_with_ratings_and_serializes():
    slugger = BatSpec.from_ratings(_ratings(power=95.0, contact=50.0, vision=50.0, hand="R"))
    slap = BatSpec.from_ratings(_ratings(power=35.0, contact=95.0, vision=95.0, hand="L"))
    assert slugger.swing_speed_factor > slap.swing_speed_factor
    assert slugger.restitution_base > slap.restitution_base
    assert slap.contact_tolerance_ft > slugger.contact_tolerance_ft
    assert slap.dwell_s > slugger.dwell_s
    payload = slap.to_dict()
    assert payload["batter_side"] == "L"
    assert len(payload["sections"]) == 4


def test_squared_up_swing_contacts_and_miss_whiffs():
    bat = Bat.from_ratings(_ratings(power=80.0, contact=80.0, vision=80.0))
    delivery = _delivery(x=0.0, z=2.5)
    hit = bat.resolve_swing(delivery, SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=0.0, charge=0.7), actual_zone_name="heart")
    assert hit.contacted is True
    assert hit.exit_velocity_mph is not None and hit.exit_velocity_mph > 85.0
    assert -25.0 <= hit.launch_angle_deg <= 78.0

    whiff = bat.resolve_swing(delivery, SwingInput(aim_x=0.0, aim_y=3.4, timing_offset_ms=0.0, charge=0.7), actual_zone_name="heart")
    assert whiff.contacted is False
    assert whiff.contact_tier == "WHIFF"


def test_power_and_hot_zones_increase_exit_velocity_on_identical_swing():
    delivery = _delivery(x=0.0, z=2.5)
    swing = SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=0.0, charge=0.6)
    low_power = Bat.from_ratings(_ratings(power=30.0, zones={"heart": 0.230}))
    high_power = Bat.from_ratings(_ratings(power=98.0, zones={"heart": 0.480}))
    res_low = low_power.resolve_swing(delivery, swing, actual_zone_name="heart")
    res_high = high_power.resolve_swing(delivery, swing, actual_zone_name="heart")
    assert res_low.contacted and res_high.contacted
    assert res_high.exit_velocity_mph > res_low.exit_velocity_mph


def test_handedness_mirrors_pull_spray_and_handles_switch_hitters():
    delivery = _delivery(x=0.0, z=2.5, hb=0.0, ivb=10.0)
    early_swing = SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=-20.0, charge=0.6)
    rhh = Bat.from_ratings(_ratings(hand="R"))
    lhh = Bat.from_ratings(_ratings(hand="L"))
    switch_vs_rhp = Bat.from_ratings(_ratings(hand="S", pitcher_hand="R"))

    res_r = rhh.resolve_swing(delivery, early_swing, actual_zone_name="heart")
    res_l = lhh.resolve_swing(delivery, early_swing, actual_zone_name="heart")
    res_s = switch_vs_rhp.resolve_swing(delivery, early_swing, actual_zone_name="heart")
    assert res_r.contacted and res_l.contacted and res_s.contacted
    assert res_r.spray_angle_deg < 0.0  # RHH pulls to LF (-X)
    assert res_l.spray_angle_deg > 0.0  # LHH pulls to RF (+X)
    assert res_s.spray_angle_deg > 0.0  # Switch vs RHP bats L


def test_pitch_path_ends_at_realized_plate_and_mirrors_lhp_break():
    path_r = build_pitch_path(_delivery(x=0.25, z=2.4, hb=12.0, ivb=8.0), pitcher_hand="R")
    path_l = build_pitch_path(_delivery(x=0.25, z=2.4, hb=12.0, ivb=8.0), pitcher_hand="L")
    assert math.isclose(path_r.pfx[0], 1.0, abs_tol=1e-6)
    assert math.isclose(path_l.pfx[0], -1.0, abs_tol=1e-6)
    end_pt = pitch_point_at(path_r.flight_time, path_r)
    assert math.isclose(end_pt[0], 0.25, abs_tol=1e-5)
    assert math.isclose(end_pt[1], 2.4, abs_tol=1e-5)
    assert math.isclose(end_pt[2], 0.0, abs_tol=1e-5)


def _path_delivery(pitch_name, category='Breaking', hb=17.5, ivb=3.0, power=None):
    delivery = _delivery(x=0.1, z=2.2, velo=82.5, hb=hb, ivb=ivb)
    delivery['selected_pitch'] = pitch_name
    delivery['pitch_category'] = category
    if power is not None:
        delivery['break_power'] = power
    return delivery


def test_break_power_mapping_matches_frontend_family_table():
    expected = [
        ('Spin Monster Sweeper', 'Breaking', 3.0),
        ('Sweeper', 'Breaking', 3.0),
        ('Slider', 'Breaking', 2.6),
        ('Slurve', 'Breaking', 2.6),
        ('Gyroball', 'Breaking', 2.6),
        ('Knuckle Curve', 'Breaking', 2.6),
        ('Spike Curveball', 'Breaking', 2.6),
        ('4-Seam Fastball', 'Fastball', 2.0),
        ('Power Sinker', 'Fastball', 2.0),
        ('Cutter', 'Fastball', 2.0),
        ('Changeup', 'OffSpeed', 2.0),
        ('Splitter', 'OffSpeed', 2.0),
    ]
    for name, category, power in expected:
        assert resolve_break_power(name, category) == power, name
        path = build_pitch_path(_path_delivery(name, category=category))
        assert path.break_power == power, name


def test_break_power_normalization_and_explicit_delivery_override():
    assert normalize_break_power(None) == 2.0
    assert normalize_break_power(float('nan')) == 2.0
    assert normalize_break_power(1.0) == 2.0
    assert normalize_break_power(2.8) == 2.8
    assert normalize_break_power(9.0) == 4.0

    slider_override = dict(_path_delivery('Slider'), break_power=3.2)
    assert delivery_break_power(slider_override) == 3.2
    assert build_pitch_path(slider_override).break_power == 3.2

    clamped = dict(_path_delivery('Sweeper'), break_power=99.0)
    assert build_pitch_path(clamped).break_power == 4.0
    fallback = dict(_path_delivery('Sweeper'), break_power=float('nan'))
    assert build_pitch_path(fallback).break_power == 2.0


def test_pitch_path_late_break_keeps_plate_endpoint_and_scales_with_u_power():
    for power in (2.0, 2.6, 3.0):
        path = build_pitch_path(_path_delivery('Sweeper', hb=17.5, ivb=3.0, power=power))
        baseline = PitchPath(
            release=path.release,
            plate=(path.plate[0] - path.pfx[0], path.plate[1] - path.pfx[1], path.plate[2]),
            pfx=(0.0, 0.0),
            flight_time=path.flight_time,
            break_power=power,
        )
        end = pitch_point_at(path.flight_time, path)
        assert math.isclose(end[0], path.plate[0], abs_tol=1e-9)
        assert math.isclose(end[1], path.plate[1], abs_tol=1e-9)
        assert math.isclose(end[2], path.plate[2], abs_tol=1e-9)

        for u in (0.25, 0.5, 0.6, 0.75, 1.0):
            time_s = path.flight_time * u
            actual = pitch_point_at(time_s, path)
            ghost = pitch_point_at(time_s, baseline)
            break_u = u ** power
            assert math.isclose(actual[0] - ghost[0], path.pfx[0] * break_u, abs_tol=1e-9)
            assert math.isclose(actual[1] - ghost[1], path.pfx[1] * break_u, abs_tol=1e-9)
            assert math.isclose(actual[2], ghost[2], abs_tol=1e-9)

    quad = build_pitch_path(_path_delivery('Sweeper', hb=17.5, ivb=3.0, power=2.0))
    late = build_pitch_path(_path_delivery('Sweeper', hb=17.5, ivb=3.0, power=3.0))
    baseline = PitchPath(
        release=quad.release,
        plate=(quad.plate[0] - quad.pfx[0], quad.plate[1] - quad.pfx[1], quad.plate[2]),
        pfx=(0.0, 0.0),
        flight_time=quad.flight_time,
    )
    u = 0.6
    quad_break = pitch_point_at(quad.flight_time * u, quad)[0] - pitch_point_at(quad.flight_time * u, baseline)[0]
    late_break = pitch_point_at(late.flight_time * u, late)[0] - pitch_point_at(late.flight_time * u, baseline)[0]
    assert math.isclose(quad_break, (17.5 / 12.0) * 0.36, abs_tol=1e-9)
    assert math.isclose(late_break, (17.5 / 12.0) * 0.216, abs_tol=1e-9)


def test_pitch_velocity_matches_finite_difference_for_late_break():
    h = 1e-5
    for power in (2.6, 3.0):
        path = build_pitch_path(_path_delivery('Slider' if power == 2.6 else 'Sweeper', power=power))
        for u in (0.25, 0.6, 0.9):
            time_s = path.flight_time * u
            before = pitch_point_at(time_s - h, path)
            after = pitch_point_at(time_s + h, path)
            velocity = pitch_velocity_at(time_s, path)
            assert math.isclose(velocity[0], (after[0] - before[0]) / (2 * h), abs_tol=1e-4)
            assert math.isclose(velocity[1], (after[1] - before[1]) / (2 * h), abs_tol=1e-4)
            assert math.isclose(velocity[2], (after[2] - before[2]) / (2 * h), abs_tol=1e-4)

    path = build_pitch_path(_path_delivery('Sweeper', power=3.0))
    plate_velocity = pitch_velocity_at(path.flight_time, path)
    expected_x = (
        path.plate[0]
        - path.pfx[0]
        - path.release[0]
        + 3.0 * path.pfx[0]
    ) / path.flight_time
    assert math.isclose(plate_velocity[0], expected_x, abs_tol=1e-9)


def test_swing_input_sanitizes_non_finite_and_out_of_range_values():
    assert SwingInput.from_dict({"aim_x": float("nan"), "aim_y": 2.5}) is None
    clamped = SwingInput.from_dict({"aim_x": 99.0, "aim_y": -10.0, "timing_offset_ms": 999.0, "charge": 4.0})
    assert clamped is not None
    assert clamped.aim_x == 3.5
    assert clamped.aim_y == 1.0
    assert clamped.timing_offset_ms == 150.0
    assert clamped.charge == 1.0


def test_standalone_import_of_bat_and_cpu_swing_planner_has_no_cycle():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from backend.engine.batting_engine.bat import Bat; from backend.engine.ai.batting import CpuSwingPlanner",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_timing_sweep_smoothly_shifts_spray_pull_to_oppo_and_continues_past_plate():
    bat = Bat.from_ratings(_ratings(power=80.0, contact=80.0, vision=80.0, hand="R"))
    delivery = _delivery(x=0.0, z=2.5, hb=0.0, ivb=10.0)
    timings = [-55.0, -50.0, -45.0, 0.0, 45.0, 50.0, 60.0, 65.0]
    sprays = []
    for t_ms in timings:
        res = bat.resolve_swing(
            delivery,
            SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=t_ms, charge=0.7),
            actual_zone_name="heart",
        )
        assert res.contacted is True, f"Expected contact at timing={t_ms}ms"
        sprays.append(res.spray_angle_deg)

    # RHH: early is pull (< 0), late is oppo (> 0), monotonically non-decreasing.
    assert sprays[0] < -35.0
    assert sprays[-1] > 0.0
    for earlier, later in zip(sprays, sprays[1:]):
        assert later >= earlier - 0.5


def test_ev_scales_with_power_and_charge_without_122_saturation():
    delivery = _delivery(x=0.0, z=2.5)
    evs_by_power = []
    for power in (30.0, 60.0, 95.0):
        bat = Bat.from_ratings(_ratings(power=power, contact=75.0, vision=75.0))
        evs_by_charge = []
        for charge in (0.2, 0.6, 1.0):
            res = bat.resolve_swing(
                delivery,
                SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=0.0, charge=charge),
                actual_zone_name="heart",
            )
            assert res.contacted is True
            assert res.exit_velocity_mph < 122.0
            evs_by_charge.append(res.exit_velocity_mph)
        assert evs_by_charge[0] < evs_by_charge[1] < evs_by_charge[2]
        evs_by_power.append(evs_by_charge)

    for charge_idx in range(3):
        assert evs_by_power[0][charge_idx] < evs_by_power[1][charge_idx] < evs_by_power[2][charge_idx]
    assert 92.0 <= evs_by_power[2][2] <= 120.0


def test_build_pitch_path_reads_release_point_ft_and_uses_handed_fallback():
    delivery_with_ft = {
        **_delivery(),
        "release_point_ft": {"x": -2.1, "y": 54.0, "z": 6.2},
    }
    path_ft = build_pitch_path(delivery_with_ft, pitcher_hand="R")
    assert path_ft.release == (-2.1, 6.2, -54.0)

    path_rhp = build_pitch_path(_delivery(), pitcher_hand="R")
    path_lhp = build_pitch_path(_delivery(), pitcher_hand="L")
    assert path_rhp.release == (-1.85, 5.9, -54.6)
    assert path_lhp.release == (1.85, 5.9, -54.6)


def test_bat_handles_nullable_and_zero_delivery_keys():
    bat = Bat.from_ratings(_ratings(power=75.0, contact=75.0, vision=75.0))
    nullable_delivery = {
        "velocity_mph": None,
        "release_speed_mph": None,
        "horizontal_break_in": None,
        "induced_vertical_break_in": None,
        "realized_x": None,
        "realized_z": None,
        "pitch_effectiveness": None,
    }
    res_null = bat.resolve_swing(
        nullable_delivery,
        SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=0.0, charge=0.7),
    )
    assert res_null.contacted is True

    zero_delivery = {
        "velocity_mph": 93.0,
        "release_speed_mph": 93.0,
        "horizontal_break_in": 0.0,
        "induced_vertical_break_in": 0.0,
        "realized_x": 0.0,
        "realized_z": 0.0,
        "pitch_effectiveness": 0.0,
    }
    path_zero = build_pitch_path(zero_delivery)
    assert path_zero.plate == (0.0, 0.0, 0.0)


def test_swing_input_from_dict_handles_none_optionals_and_rejects_booleans():
    parsed = SwingInput.from_dict({"aim_x": 0.0, "aim_y": 2.5, "timing_offset_ms": None, "charge": None})
    assert parsed is not None
    assert parsed.timing_offset_ms == 0.0
    assert parsed.charge == 0.5
    assert SwingInput.from_dict({"aim_x": True, "aim_y": 2.5}) is None
    assert SwingInput.from_dict({"aim_x": 0.0, "aim_y": 2.5, "charge": False}) is None


def test_vertical_aim_above_vs_below_ball_shifts_launch_angle():
    bat = Bat.from_ratings(_ratings(power=75.0, contact=80.0, vision=80.0))
    delivery = _delivery(x=0.0, z=2.5)
    high_aim = bat.resolve_swing(
        delivery,
        SwingInput(aim_x=0.0, aim_y=2.62, timing_offset_ms=0.0, charge=0.6),
        actual_zone_name="heart",
    )
    low_aim = bat.resolve_swing(
        delivery,
        SwingInput(aim_x=0.0, aim_y=2.38, timing_offset_ms=0.0, charge=0.6),
        actual_zone_name="heart",
    )
    assert high_aim.contacted and low_aim.contacted
    assert high_aim.launch_angle_deg < low_aim.launch_angle_deg


def test_bat_contact_result_spin_defaults_and_clamp_spin_rpm():
    from backend.engine.batting_engine.bat import (
        BACKSPIN_MAX_RPM,
        BACKSPIN_MIN_RPM,
        SIDESPIN_MAX_RPM,
        SIDESPIN_MIN_RPM,
        BatContactResult,
        clamp_spin_rpm,
    )

    legacy = BatContactResult(
        contacted=True, exit_velocity_mph=98.0, launch_angle_deg=22.0,
        spray_angle_deg=-10.0, contact_offset_ft=2.1, bat_speed_mph=72.0, contact_tier="BARREL",
    )
    assert legacy.backspin_rpm is None and legacy.sidespin_rpm is None
    assert clamp_spin_rpm(0.0, 0.0) == (0.0, 0.0)
    assert clamp_spin_rpm(None, None) == (None, None)
    assert clamp_spin_rpm(9999.0, -9999.0) == (BACKSPIN_MAX_RPM, SIDESPIN_MIN_RPM)
    assert clamp_spin_rpm(-9999.0, 9999.0) == (BACKSPIN_MIN_RPM, SIDESPIN_MAX_RPM)
    assert clamp_spin_rpm(math.nan, math.inf) == (None, None)
    assert clamp_spin_rpm(True, False) == (None, None)


def test_bat_resolve_swing_derives_physically_signed_backspin_and_sidespin():
    from backend.engine.batting_engine.bat import BACKSPIN_MAX_RPM, BACKSPIN_MIN_RPM

    bat = Bat.from_ratings(_ratings(power=80.0, contact=80.0, vision=80.0, hand="R"))
    delivery = _delivery(x=0.0, z=2.5)
    undercut = bat.resolve_swing(
        delivery,
        SwingInput(aim_x=0.0, aim_y=2.38, timing_offset_ms=0.0, charge=0.7),
        actual_zone_name="heart",
    )
    topped = bat.resolve_swing(
        delivery,
        SwingInput(aim_x=0.0, aim_y=2.62, timing_offset_ms=0.0, charge=0.7),
        actual_zone_name="heart",
    )
    assert undercut.contacted and topped.contacted
    assert undercut.backspin_rpm is not None and topped.backspin_rpm is not None
    assert undercut.sidespin_rpm is not None and topped.sidespin_rpm is not None
    assert undercut.backspin_rpm > topped.backspin_rpm
    assert BACKSPIN_MIN_RPM <= topped.backspin_rpm <= BACKSPIN_MAX_RPM


def test_sanitize_delivery_for_bat_preserves_zero_and_inherits_velocity():
    from backend.engine.batting_engine.bat import sanitize_delivery_for_bat

    empty = sanitize_delivery_for_bat(None)
    assert empty["realized_x"] == 0.0
    assert empty["realized_z"] == 2.5
    assert empty["pitch_effectiveness"] == 80.0
    assert empty["velocity_mph"] == 93.0
    assert empty["release_speed_mph"] == 93.0
    assert empty["horizontal_break_in"] == 0.0
    assert empty["induced_vertical_break_in"] == 0.0

    raw = {
        "realized_x": 0.0,
        "realized_z": 0.0,
        "pitch_effectiveness": 0.0,
        "velocity_mph": 97.5,
        "horizontal_break_in": 0.0,
        "induced_vertical_break_in": 0.0,
    }
    clean = sanitize_delivery_for_bat(raw)
    assert clean is not raw
    assert clean["realized_x"] == 0.0
    assert clean["realized_z"] == 0.0
    assert clean["pitch_effectiveness"] == 0.0
    assert clean["release_speed_mph"] == 97.5

    explicit_rel = sanitize_delivery_for_bat({"velocity_mph": 91.0, "release_speed_mph": 99.0})
    assert explicit_rel["release_speed_mph"] == 99.0
