"""Feature extraction, zone bucketing, shrinkage, and baseline tests."""

import math

import pandas as pd
import pytest

from scripts.statcast.features import (
    ZONE_NAMES,
    batter_zone_stats,
    classify_plate_zone,
    command_rating_from_spread_in,
    command_summary,
    league_baselines,
    max_error_radius_for_command,
    pa_summary,
    pitch_metrics,
    spray_angle_deg,
    zone_residuals,
)


def test_pa_summary_on_golden_fixture(canonical):
    summary = pa_summary(canonical)
    assert summary["pa"] == 13
    assert summary["ab"] == 12
    assert summary["k"] == 4
    assert summary["bb"] == 1
    assert summary["hbp"] == 0
    assert summary["hr"] == 1
    assert summary["hits"] == 4
    assert summary["singles"] == 3
    assert math.isclose(summary["babip"], 3 / 7, abs_tol=1e-3)
    assert math.isclose(summary["k_pct"], 4 / 13 * 100, abs_tol=0.02)
    assert math.isclose(summary["bb_pct"], 1 / 13 * 100, abs_tol=0.02)
    assert math.isclose(summary["hr_pct"], 1 / 13 * 100, abs_tol=0.02)


def test_pitch_metrics_on_synthetic_rows():
    df = pd.DataFrame(
        [
            # in-zone swing and miss
            {"description": "swinging_strike", "zone": 5, "events": None},
            # out-of-zone swing and miss (chase)
            {"description": "swinging_strike_blocked", "zone": 11, "events": None},
            # ground-ball single
            {
                "description": "hit_into_play",
                "zone": 5,
                "events": "single",
                "bb_type": "ground_ball",
                "launch_speed": 90.0,
                "launch_angle": -5.0,
                "hc_x": 120.0,
                "hc_y": 170.0,
            },
            # home run fly ball
            {
                "description": "hit_into_play",
                "zone": 5,
                "events": "home_run",
                "bb_type": "fly_ball",
                "launch_speed": 105.0,
                "launch_angle": 25.0,
                "hc_x": 160.0,
                "hc_y": 30.0,
            },
        ]
    )
    metrics = pitch_metrics(df)
    assert metrics["pitch_count"] == 4
    assert metrics["swing_count"] == 4  # includes balls in play
    assert metrics["whiff_count"] == 2
    assert metrics["whiff_pct"] == 50.0
    assert metrics["zone_pct"] == 75.0
    assert metrics["chase_pct"] == 100.0  # 1 swing on 1 out-of-zone pitch
    assert metrics["bip_count"] == 2
    assert metrics["gb_pct"] == 50.0
    assert metrics["hard_hit_pct"] == 50.0
    assert metrics["ev_mean"] == 97.5
    assert metrics["ev_p90"] == 103.5
    assert metrics["la_mean"] == 10.0


def test_foul_ball_is_swing_but_not_whiff_or_bip():
    df = pd.DataFrame(
        [
            {"description": "foul", "zone": 5, "events": None},
            {"description": "called_strike", "zone": 5, "events": None},
        ]
    )
    metrics = pitch_metrics(df)
    assert metrics["swing_count"] == 1
    assert metrics["whiff_count"] == 0
    assert metrics["bip_count"] == 0
    assert metrics["whiff_pct"] == 0.0


def test_zero_swing_rates_are_safe():
    df = pd.DataFrame([{"description": "ball", "zone": 11, "events": None}])
    metrics = pitch_metrics(df)
    assert metrics["whiff_pct"] == 0.0
    assert metrics["chase_pct"] == 0.0


def test_spray_angle_sign_convention():
    center = spray_angle_deg(125.42, 80.0)
    assert math.isclose(center, 0.0, abs_tol=1e-6)
    assert spray_angle_deg(180.0, 100.0) > 0  # right field
    assert spray_angle_deg(70.0, 100.0) < 0  # left field


def test_zone_bucketing_is_batter_relative():
    # RHB (stands -X): -X is inside, +X is away.
    assert classify_plate_zone(-0.6, 1.7, "R") == "lower-in"
    assert classify_plate_zone(0.6, 1.7, "R") == "lower-away"
    assert classify_plate_zone(0.0, 2.5, "R") == "heart"
    assert classify_plate_zone(-0.6, 2.5, "R") == "middle-in"
    assert classify_plate_zone(0.6, 2.5, "R") == "middle-away"
    assert classify_plate_zone(0.0, 3.2, "R") == "upper-middle"

    # LHB (stands +X): mirror in/away, including chase labels.
    assert classify_plate_zone(-0.6, 1.7, "L") == "lower-away"
    assert classify_plate_zone(0.6, 1.7, "L") == "lower-in"
    assert classify_plate_zone(1.0, 2.5, "L") == "chase-in"
    assert classify_plate_zone(-1.0, 2.5, "L") == "chase-away"
    assert classify_plate_zone(0.0, 3.8, "L") == "chase-high"
    assert classify_plate_zone(0.0, 1.0, "L") == "chase-low"


def test_zone_bucketing_uses_batter_strike_zone_bounds():
    # A pitch at z=3.4 is in the default zone but above a shorter batter zone.
    assert classify_plate_zone(0.0, 3.4, "R", sz_top=3.2, sz_bot=1.6) == "chase-high"
    assert classify_plate_zone(0.0, 3.0, "R", sz_top=3.2, sz_bot=1.6) == "upper-middle"


def test_command_residuals_and_rating_mapping():
    rows = []
    # Zone 5 center is (0, 2.5); residuals dx=+0.1 ft (1.2 in), dz=0.
    for offset in (-0.1, 0.1, -0.1, 0.1):
        rows.append({"zone": 5, "plate_x": offset, "plate_z": 2.5})
    df = pd.DataFrame(rows)
    residuals = zone_residuals(df)
    assert len(residuals) == 4
    assert residuals["radial_in"].max() == pytest.approx(1.2, abs=0.001)
    summary = command_summary(df)
    assert summary["samples"] == 4
    assert summary["covariance"][0][0] == pytest.approx(1.92, abs=0.05)
    assert summary["covariance"][1][1] == pytest.approx(0.0, abs=0.01)
    assert summary["spread_in"] > 0

    tight = command_rating_from_spread_in(0.5)
    loose = command_rating_from_spread_in(8.0)
    assert tight > loose
    assert 40.0 <= loose <= 99.0
    assert 40.0 <= tight <= 99.0
    assert max_error_radius_for_command(99.0) == 3.0
    assert max_error_radius_for_command(40.0) == 21.0
    assert max_error_radius_for_command(tight) < max_error_radius_for_command(loose)


def test_hot_zone_shrinkage_and_fallback():
    rows = []
    for _ in range(21):
        rows.append(
            {
                "plate_x": -0.6,  # RHB lower-in
                "plate_z": 1.7,
                "stand": "R",
                "events": "single",
                "estimated_woba_using_speedangle": 0.9,
                "zone": 7,
            }
        )
    df = pd.DataFrame(rows)
    zones = batter_zone_stats(df, bats="R", min_zone_bip=20, shrink_k=25)
    assert [z["zone"] for z in zones] == list(ZONE_NAMES)
    lower_in = next(z for z in zones if z["zone"] == "lower-in")
    assert lower_in["source"] == "statcast"
    assert lower_in["sample_size"] == 21
    assert lower_in["observed_xwoba"] == 0.9
    expected = round((21 * 0.9 + 25 * 0.315) / 46.0, 3)
    assert lower_in["xwoba"] == expected
    assert lower_in["xwoba"] < 0.9  # shrunk toward league average
    assert lower_in["label"] == "Hot"
    assert lower_in["confidence"] == 1.0

    heart = next(z for z in zones if z["zone"] == "heart")
    assert heart["source"] == "fallback"
    assert heart["sample_size"] == 0
    assert heart["xwoba"] == 0.315
    assert heart["confidence"] == 0.0
    assert heart["label"] == "Neutral"

    # LHB mirror: the same -X location is lower-away instead of lower-in.
    lhb_zones = batter_zone_stats(df.assign(stand="L"), bats="L", min_zone_bip=20, shrink_k=25)
    lhb_away = next(z for z in lhb_zones if z["zone"] == "lower-away")
    lhb_in = next(z for z in lhb_zones if z["zone"] == "lower-in")
    assert lhb_away["source"] == "statcast"
    assert lhb_in["source"] == "fallback"


def test_zone_below_threshold_is_fallback_with_partial_confidence():
    rows = [
        {
            "plate_x": -0.6,
            "plate_z": 1.7,
            "stand": "R",
            "events": "single",
            "estimated_woba_using_speedangle": 0.9,
            "zone": 7,
        }
        for _ in range(5)
    ]
    zones = batter_zone_stats(pd.DataFrame(rows), bats="R", min_zone_bip=20, shrink_k=25)
    lower_in = next(z for z in zones if z["zone"] == "lower-in")
    assert lower_in["source"] == "fallback"
    assert lower_in["sample_size"] == 5
    assert lower_in["confidence"] == pytest.approx(5 / 20.0, abs=1e-3)
    assert lower_in["xwoba"] == 0.315


def test_league_baselines_structure(canonical):
    baselines = league_baselines(canonical)
    assert baselines["row_count"] == 31
    assert baselines["pa"]["pa"] == 13
    assert set(baselines["pitch_types"].keys()) == {"CH", "FF", "SI", "SL", "ST"}
    ff = baselines["pitch_types"]["FF"]
    assert ff["id"] == "4SFB"
    assert ff["pitch_count"] > 0
    assert sum(pt["usage_pct"] for pt in baselines["pitch_types"].values()) == pytest.approx(1.0, abs=1e-3)
    assert "ev" in baselines["batted_ball"]
    assert "covariance" in baselines["command"]
    assert "FF" in baselines["command_by_pitch_type"]
