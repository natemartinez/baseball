"""Profile-generator feature/shape/determinism/fallback tests."""

import copy
import json

import pytest

from backend.engine.models.player import Player
from scripts.statcast.features import ZONE_NAMES
from scripts.statcast.profiles import (
    artifact_checksum,
    build_profiles,
    find_seed_match,
)


def _build(savant_raw, test_roster, low_thresholds, seed_players=None, generated_at="2026-05-02T00:00:00+00:00"):
    return build_profiles(
        savant_raw,
        roster_data=test_roster,
        seed_players=seed_players or [],
        thresholds=low_thresholds,
        generated_at=generated_at,
    )


def _profile(artifact, name):
    return next(p for p in artifact["players"] if p["name"] == name)


def test_profiles_artifact_metadata_and_deterministic_checksum(savant_raw, test_roster, low_thresholds):
    first = _build(savant_raw, test_roster, low_thresholds)
    second = _build(savant_raw, test_roster, low_thresholds)
    assert artifact_checksum(first) == artifact_checksum(second)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)

    assert first["schema_version"] == "statcast-profiles-v1"
    assert first["source"] == "baseball_savant_statcast"
    assert first["generated_at"] == "2026-05-02T00:00:00+00:00"
    assert first["row_count"] == 31
    assert first["date_range"] == {"start": "2026-05-01", "end": "2026-05-01"}
    assert first["profiles_meta"]["total_players"] == 4
    assert first["profiles_meta"]["statcast_players"] == 4
    assert first["profiles_meta"]["fallback_players"] == 0
    assert "league_baselines" in first

    # Different generated_at must change checksum (provenance matters).
    third = _build(savant_raw, test_roster, low_thresholds, generated_at="2026-05-03T00:00:00+00:00")
    assert artifact_checksum(first) != artifact_checksum(third)


def test_pitcher_profile_arsenal_contract(savant_raw, test_roster, low_thresholds):
    artifact = _build(savant_raw, test_roster, low_thresholds)
    righty = _profile(artifact, "Righty, Test")
    assert righty["source"] == "statcast"
    assert righty["mlb_id"] == 900001
    assert righty["jersey_number"] == 12
    assert righty["position"] == "SP"
    assert righty["confidence"] == 1.0
    assert righty["sample_size"]["pitches"] == 20
    assert righty["sample_size"]["pitch_types"]["4SFB"] == 9

    arsenal = righty["arsenal"]
    assert {a["id"] for a in arsenal} == {"4SFB", "CH", "SL", "SI"}
    assert sum(a["usage_pct"] for a in arsenal) == pytest.approx(1.0, abs=1e-3)
    ids = {a["id"] for a in arsenal}
    for pitch in arsenal:
        assert pitch["name"] == pitch["pitch"]
        assert pitch["category"] in ("FASTBALL", "BREAKING", "OFFSPEED")
        assert pitch["velocity_min_mph"] <= pitch["velocity_mph"] <= pitch["velocity_max_mph"]
        assert pitch["velocity_display"].endswith("mph")
        assert "–" in pitch["velocity_display"]
        assert pitch["command"] == pitch["control_rating"]
        assert pitch["spin_rpm"] == pitch["spin_rate_rpm"]
        assert 0.0 <= pitch["spin_axis_deg"] < 360.0
        assert pitch["max_radius_inches"] > 0
        assert pitch["sigma"] > 0
        for key in ("whiff_pct", "chase_pct", "gb_pct", "stuff_plus", "zone_pct", "run_value"):
            assert key in pitch["statcast"]
        assert pitch["sample_size"] >= 2
        assert pitch["source"] == "statcast"
        for partner in pitch["tunnel_partners"]:
            assert partner in ids and partner != pitch["id"]

    # Fastball averages match fixture rows (9 RHP four-seamers, mean ~96.08).
    ff = next(a for a in arsenal if a["id"] == "4SFB")
    assert ff["velocity_mph"] == pytest.approx(96.1, abs=0.2)
    assert ff["horizontal_break_in"] < 0  # RHP fastball arm-side
    assert ff["induced_vertical_break_in"] > 10

    # Engine pitch hydration aliases.
    for pitch in arsenal:
        loaded = Player.from_dict({"name": righty["name"], "position": "SP", "arsenal": arsenal})
        assert loaded.get_pitch_fast(pitch["id"]) is not None

    motion = righty["motion_bio"]
    assert motion["arm_slot"] in (
        "OVER_TOP",
        "HIGH_THREE_QUARTERS",
        "THREE_QUARTERS",
        "LOW_THREE_QUARTERS",
        "SIDEARM",
    )
    assert motion["release_point_ft"]["x"] < 0  # RHP releases from third-base side
    assert motion["release_point_ft"]["y"] > 50
    assert motion["release_point_ft"]["z"] > 5

    ratings = righty["ratings"]
    for key in (
        "velocity_rating",
        "break_rating",
        "arm_strength",
        "control",
        "stamina",
        "composure",
        "consistency",
    ):
        assert key in ratings
        assert 0 <= ratings[key] <= 100
    assert righty["season_stats"]["strikeouts"] > 0


def test_lhp_profile_mirrors_break_and_release_side(savant_raw, test_roster, low_thresholds):
    artifact = _build(savant_raw, test_roster, low_thresholds)
    lefty = _profile(artifact, "Lefty, Test")
    assert lefty["throws"] == "L"
    assert lefty["source"] == "statcast"
    sweeper = next(a for a in lefty["arsenal"] if a["id"] == "ST")
    assert sweeper["horizontal_break_in"] == pytest.approx(17.76, abs=0.2)
    assert sweeper["induced_vertical_break_in"] == pytest.approx(3.96, abs=0.2)
    fastball = next(a for a in lefty["arsenal"] if a["id"] == "4SFB")
    assert fastball["horizontal_break_in"] < 0  # LHP arm-side
    assert lefty["motion_bio"]["release_point_ft"]["x"] > 0  # LHP first-base side


def test_batter_profile_ratings_platoons_and_hot_zones(savant_raw, test_roster, low_thresholds):
    df = savant_raw.copy()
    df["estimated_woba_using_speedangle"] = df["events"].map(
        {
            "home_run": 1.85,
            "single": 0.90,
            "field_out": 0.0,
            "strikeout": 0.0,
            "walk": 0.69,
        }
    )
    artifact = _build(df, test_roster, low_thresholds)
    batter = _profile(artifact, "Batter, Right")
    assert batter["source"] == "statcast"
    assert batter["mlb_id"] == 900101
    assert batter["sample_size"]["pa"] == 10
    assert batter["sample_size"]["pitches"] == 22
    for key in ("power", "contact", "vision", "speed", "fielding"):
        assert 0 <= batter["ratings"][key] <= 100
    assert "fielding" in batter["fallback_fields"]  # no Statcast fielding feed

    zones = batter["zone_xwoba"]
    assert len(zones) == 13
    assert [z["zone"] for z in zones] == list(ZONE_NAMES)
    for zone in zones:
        assert zone["source"] in ("statcast", "fallback")
        assert 0.0 <= zone["xwoba"] <= 2.0
        assert "confidence" in zone and "sample_size" in zone
    statcast_zones = [z for z in zones if z["source"] == "statcast"]
    assert len(statcast_zones) >= 1

    assert "vs_L" in batter["platoon_splits"]
    assert "vs_R" in batter["platoon_splits"]
    assert batter["platoon_splits"]["vs_R"]["pa"] >= 5
    assert batter["platoon_splits"]["vs_R"]["source"] == "statcast"
    assert batter["platoon_splits"]["vs_L"]["pa"] > 0
    assert batter["platoon_splits"]["vs_L"]["source"] == "fallback"

    season = batter["season_stats"]
    assert season["home_runs"] == 1
    assert season["walks"] == 1
    assert season["strikeouts"] >= 1
    assert 0.0 <= season["avg"] <= 1.0
    assert 0.0 <= season["ops"] <= 3.0


def test_profile_records_hydrate_via_player_from_dict(savant_raw, test_roster, low_thresholds):
    artifact = _build(savant_raw, test_roster, low_thresholds)
    for profile in artifact["players"]:
        player = Player.from_dict(profile)
        assert player.name == profile["name"]
        assert player.id == profile["id"]
        if profile.get("arsenal"):
            assert player.is_pitcher
            assert len(player.pitch_arsenal) == len(profile["arsenal"])
            assert player.get_rating("Velocity") == profile["ratings"]["velocity_rating"]
            assert player.get_rating("Control") == profile["ratings"]["control"]
        else:
            assert not player.is_pitcher
            assert player.get_rating("Power") == profile["ratings"]["power"]
            assert set(player.zone_xwoba.keys()) == set(ZONE_NAMES)


def test_sample_threshold_fallbacks_and_seed_preservation(savant_raw, test_roster, seed_players):
    high_thresholds = {
        "min_pitch_type_pitches": 999,
        "min_pitcher_pitches": 999,
        "min_batter_pa": 999,
        "min_zone_bip": 999,
        "zone_shrink_k": 25,
    }
    roster = copy.deepcopy(test_roster)
    roster["teams"]["NYM"]["all_players"].append(
        {
            "mlb_id": None,
            "name": "Nolan McLean",
            "team": "NYM",
            "jersey_number": "56",
            "position": "P",
            "is_pitcher": True,
            "bats": "R",
            "throws": "R",
            "season_stats": {"gamesStarted": 18},
        }
    )
    artifact = _build(savant_raw, roster, high_thresholds, seed_players=seed_players)
    assert artifact["profiles_meta"]["fallback_players"] == 5
    assert artifact["profiles_meta"]["statcast_players"] == 0
    righty = _profile(artifact, "Righty, Test")
    assert righty["source"] == "fallback"
    assert righty["confidence"] < 1.0
    assert righty["fallback_reasons"] == ["insufficient_pitch_sample"]
    assert righty["sample_size"]["pitches"] == 20

    mclean = _profile(artifact, "Nolan McLean")
    assert mclean["source"] == "fallback"
    assert mclean["id"] == 101  # preserved curated seed id
    assert mclean["ratings"]["velocity_rating"] == 98  # preserved curated seed ratings
    assert len(mclean["arsenal"]) == 4
    assert find_seed_match(seed_players, "nolan mclean")["id"] == 101


def test_profiles_without_roster_derive_targets_from_data(savant_raw, low_thresholds):
    artifact = build_profiles(
        savant_raw,
        roster_data=None,
        seed_players=[],
        thresholds=low_thresholds,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    ids = {p["mlb_id"] for p in artifact["players"]}
    assert {900001, 900002, 900101, 900102}.issubset(ids)
    assert artifact["profiles_meta"]["total_players"] >= 4
