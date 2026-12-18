"""Calibration artifact, comparison-band, and deterministic simulation gate tests."""

import copy
import math

import pytest

from scripts.statcast.profiles import build_profiles
from scripts.validate_statcast import (
    DEFAULT_TOLERANCES,
    build_team_rosters,
    compare_empirical_simulation,
    simulate_league,
    validate_profiles,
)


def _artifact(savant_raw, test_roster, low_thresholds, seed_players):
    return build_profiles(
        savant_raw,
        roster_data=test_roster,
        seed_players=seed_players,
        thresholds=low_thresholds,
        generated_at="2026-05-02T00:00:00+00:00",
    )


def test_compare_flags_out_of_band_deltas():
    empirical = {
        "pa": {"k_pct": 22.0, "bb_pct": 8.5, "hr_pct": 3.0, "babip": 0.300},
        "pitch": {
            "whiff_pct": 25.0,
            "chase_pct": 28.0,
            "zone_pct": 49.0,
            "gb_pct": 42.0,
            "ev_mean": 88.5,
            "la_mean": 12.0,
            "spray_mean": 0.0,
        },
        "command": {"radial_rms_in": 6.0},
    }
    simulated = {
        "pa": {"k_pct": 35.0, "bb_pct": 9.0, "hr_pct": 3.2, "babip": 0.305},
        "pitch": {
            "whiff_pct": 26.0,
            "chase_pct": 29.0,
            "zone_pct": 48.0,
            "gb_pct": 41.0,
            "ev_mean": 89.0,
            "la_mean": 12.5,
            "spray_mean": 0.5,
        },
        "command": {"radial_miss_mean_in": 6.2},
    }
    result = compare_empirical_simulation(empirical, simulated)
    assert set(result["metrics"].keys()) == set(DEFAULT_TOLERANCES.keys())
    assert result["out_of_band"] == ["k_pct"]
    assert result["metrics"]["k_pct"]["within_band"] is False
    assert result["metrics"]["k_pct"]["delta"] == 13.0
    assert result["metrics"]["bb_pct"]["within_band"] is True
    for row in result["metrics"].values():
        assert row["tolerance"] >= 0
        assert math.isfinite(row["delta"])


def test_simulate_league_is_deterministic_and_bounded(seed_players):
    rosters = build_team_rosters(seed_players)
    first = simulate_league(rosters, sim_pa=8, seed=123)
    second = simulate_league(rosters, sim_pa=8, seed=123)
    assert first == second
    assert first["simulation"]["sim_pa"] == 8
    assert first["simulation"]["pa_completed"] <= 8
    assert first["pitch"]["pitch_count"] >= first["simulation"]["pa_completed"]
    assert 0.0 <= first["pa"]["k_pct"] <= 100.0
    assert 0.0 <= first["pitch"]["whiff_pct"] <= 100.0
    assert 0.0 <= first["pitch"]["zone_pct"] <= 100.0
    assert 0.0 <= first["pa"]["babip"] <= 1.0
    assert "by_pitch_type" in first
    assert "by_platoon" in first
    assert "by_count" in first
    assert first["command"]["samples"] >= 0

    different_seed = simulate_league(rosters, sim_pa=8, seed=124)
    assert different_seed["simulation"]["seed"] == 124


def test_validate_profiles_artifact_schema_and_candidate_gate(
    savant_raw, test_roster, low_thresholds, seed_players
):
    profiles_data = _artifact(savant_raw, test_roster, low_thresholds, seed_players)
    result = validate_profiles(
        profiles_data,
        seed_players=seed_players,
        sim_pa=10,
        random_seed=7,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    assert result["schema_version"] == "statcast-calibration-v1"
    assert result["source"] == "statcast_profiles_validation"
    assert result["generated_at"] == "2026-05-02T00:00:00+00:00"
    assert result["status"] in ("pass", "warn")
    assert result["provenance"]["row_count"] == 31
    assert result["provenance"]["date_range"] == {"start": "2026-05-01", "end": "2026-05-01"}

    assert set(result["empirical"].keys()) >= {"pa", "pitch", "batted_ball", "command", "pitch_types"}
    assert result["baseline"]["simulation"]["simulation"]["sim_pa"] == 10
    assert result["baseline"]["simulation"]["simulation"]["seed"] == 7
    assert result["candidate"]["skipped"] is False
    assert result["candidate"]["simulation"]["simulation"]["sim_pa"] == 10
    assert result["candidate"]["simulation"]["simulation"]["seed"] == 7

    for section in (result["baseline"], result["candidate"]):
        comparison = section["comparison"]
        assert set(comparison["metrics"].keys()) == set(DEFAULT_TOLERANCES.keys())
        assert section["out_of_band"] == [
            name for name, row in comparison["metrics"].items() if not row["within_band"]
        ]
        for row in comparison["metrics"].values():
            assert math.isfinite(row["empirical"])
            assert math.isfinite(row["simulated"])
            assert math.isfinite(row["delta"])
            assert row["tolerance"] > 0

    assert result["players"]["total"] == 4
    assert result["players"]["statcast"] == 4
    assert result["players"]["fallback"] == 0
    assert result["players"]["missing_fields"] == []
    assert result["tolerances"]["k_pct"] == DEFAULT_TOLERANCES["k_pct"]
    assert result["out_of_band"] == result["candidate"]["out_of_band"]
    for section in (result["baseline"], result["candidate"]):
        segments = section["segments"]
        assert set(segments.keys()) == {"pitch_types", "platoons", "counts"}
        for group in segments.values():
            assert "metrics" in group and "out_of_band" in group


def test_validate_profiles_flags_below_threshold_and_missing_fields(
    savant_raw, test_roster, low_thresholds, seed_players
):
    high_thresholds = {
        "min_pitch_type_pitches": 999,
        "min_pitcher_pitches": 999,
        "min_batter_pa": 999,
        "min_zone_bip": 999,
        "zone_shrink_k": 25,
    }
    profiles_data = _artifact(savant_raw, test_roster, high_thresholds, seed_players)
    result = validate_profiles(
        profiles_data,
        seed_players=seed_players,
        sim_pa=5,
        random_seed=3,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    assert result["players"]["fallback"] == 4
    assert len(result["players"]["below_threshold"]) == 4
    for entry in result["players"]["below_threshold"]:
        assert entry["source"] == "fallback"
        assert entry["confidence"] < 1.0

    # A broken profile record is flagged as missing fields.
    broken = copy.deepcopy(profiles_data)
    broken["players"][0] = {"name": "Broken Player", "mlb_id": 123}
    broken["players"][0]["source"] = "statcast"
    result2 = validate_profiles(
        broken,
        seed_players=seed_players,
        sim_pa=5,
        random_seed=3,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    names = {entry["name"] for entry in result2["players"]["missing_fields"]}
    assert "Broken Player" in names


def test_validate_profiles_is_deterministic(
    savant_raw, test_roster, low_thresholds, seed_players
):
    profiles_data = _artifact(savant_raw, test_roster, low_thresholds, seed_players)
    first = validate_profiles(
        profiles_data,
        seed_players=seed_players,
        sim_pa=6,
        random_seed=99,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    second = validate_profiles(
        profiles_data,
        seed_players=seed_players,
        sim_pa=6,
        random_seed=99,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    assert first == second
