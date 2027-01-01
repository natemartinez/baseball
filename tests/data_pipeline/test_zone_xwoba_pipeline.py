"""Tests for Task 3: Statcast xwOBA pipeline and seed auto-merge."""

import json
import math

import pytest

import backend.database.db as db
import backend.database.seed as seed
from backend.database.roster_store import roster_store


# ─── seed.py tests (no pandas dependency) ────────────────────────────────────


def _write_seed_file(path, players):
    payload = {
        "version": "2026-test",
        "players": players,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_load_players_seed_auto_merges_when_profiles_exist_and_errors_when_requested_missing(
    tmp_path, monkeypatch
):
    seed_path = tmp_path / "seed_data_2026.json"
    profiles_path = tmp_path / "statcast_profiles.json"

    base_players = [
        {
            "id": 201,
            "mlb_id": 592450,
            "name": "Aaron Judge",
            "team": "NYY",
            "position": "RF",
            "role": "batter",
            "jersey_number": 99,
            "throws": "R",
            "bats": "R",
            "vitals": {
                "height": "6' 7\"",
                "strike_zone_top": 3.523,
                "strike_zone_bottom": 1.778,
            },
            "ratings": {"power": 99, "contact": 88, "vision": 92, "speed": 72, "fielding": 89},
            "hot_zones": [{"zone": 5, "name": "heart", "slg_multiplier": 1.4}],
        }
    ]
    _write_seed_file(seed_path, base_players)

    monkeypatch.setattr(seed, "SEED_DATA_PATH", seed_path)
    monkeypatch.setattr(seed, "STATCAST_PROFILES_PATH", profiles_path)

    # Absent on disk: succeeds without error and leaves base players intact.
    without_profiles = seed.load_players_seed()
    assert len(without_profiles) == 1
    assert without_profiles[0]["vitals"]["strike_zone_top"] == 3.523

    # Explicitly requested via use_statcast_profiles=True or profiles_path: still raises.
    with pytest.raises(FileNotFoundError):
        seed.load_players_seed(use_statcast_profiles=True)
    with pytest.raises(FileNotFoundError):
        seed.load_players_seed(profiles_path=tmp_path / "explicit-missing.json")

    # Present on disk: auto-merged without needing use_statcast_profiles=True.
    profile_payload = {
        "players": [
            {
                "mlb_id": 592450,
                "name": "Aaron Judge",
                "source": "statcast",
                "confidence": 1.0,
                "vitals": {
                    "height": "6' 0\"",
                    "strike_zone_top": 3.100,
                    "strike_zone_bottom": 1.450,
                },
                "ratings": {"power": 97},
                "zone_xwoba": [
                    {"zone": "heart", "name": "heart", "xwoba": 0.485},
                    {"zone": "chase-away", "name": "chase-away", "xwoba": 0.0},
                ],
            }
        ]
    }
    profiles_path.write_text(json.dumps(profile_payload), encoding="utf-8")

    auto_merged = seed.load_players_seed()
    assert len(auto_merged) == 1
    judge = auto_merged[0]
    # Auto-merge only overlays zone_xwoba; curated ratings and vitals stay intact.
    assert judge["ratings"]["power"] == 99
    assert judge["vitals"] == {
        "height": "6' 7\"",
        "strike_zone_top": 3.523,
        "strike_zone_bottom": 1.778,
    }
    assert judge["zone_xwoba"] == [
        {"zone": "heart", "name": "heart", "xwoba": 0.485},
        {"zone": "chase-away", "name": "chase-away", "xwoba": 0.0},
    ]

    # Explicit full-profile opt-in still merges ratings and provenance.
    full_merged = seed.load_players_seed(use_statcast_profiles=True)
    assert full_merged[0]["profile_source"] == "statcast"
    assert full_merged[0]["ratings"]["power"] == 97
    assert full_merged[0]["vitals"]["strike_zone_top"] == 3.523


def test_run_seed_ignores_legacy_slg_and_preserves_zero_xwoba_and_vitals(
    tmp_path, monkeypatch
):
    seed_path = tmp_path / "seed_data_2026.json"
    profiles_path = tmp_path / "statcast_profiles.json"
    temp_db = tmp_path / "mlb.db"

    base_players = [
        {
            "id": 201,
            "mlb_id": 592450,
            "name": "Aaron Judge",
            "team": "NYY",
            "position": "RF",
            "role": "batter",
            "jersey_number": 99,
            "throws": "R",
            "bats": "R",
            "vitals": {
                "height": "6' 7\"",
                "strike_zone_top": 3.523,
                "strike_zone_bottom": 1.778,
            },
            "ratings": {"power": 99, "contact": 88, "vision": 92, "speed": 72, "fielding": 89},
            "hot_zones": [
                {"zone": 4, "name": "middle-in", "slg_multiplier": 1.45, "slugging": 0.580},
            ],
        },
        {
            "id": 202,
            "mlb_id": 665742,
            "name": "Legacy List Only",
            "team": "NYM",
            "position": "LF",
            "role": "batter",
            "jersey_number": 22,
            "throws": "L",
            "bats": "L",
            "vitals": {"strike_zone_top": 3.299, "strike_zone_bottom": 1.665},
            "ratings": {"power": 90, "contact": 85, "vision": 95, "speed": 60, "fielding": 70},
            "hot_zones": [
                {"zone": 5, "name": "heart", "slugging": 0.620, "slg_multiplier": 1.55},
                {"zone": 7, "name": "lower-in", "slg": 0.510},
            ],
        },
        {
            "id": 203,
            "mlb_id": 665743,
            "name": "Legacy Dict Only",
            "team": "NYY",
            "position": "DH",
            "role": "batter",
            "jersey_number": 27,
            "throws": "R",
            "bats": "R",
            "vitals": {},
            "ratings": {"power": 88, "contact": 70, "vision": 70, "speed": 45, "fielding": 50},
            "hot_zones": {"heart": 0.640, "chase-away": 0.150},
        },
        {
            "id": 204,
            "mlb_id": 665744,
            "name": "Dict xwOBA Batter",
            "team": "NYM",
            "position": "SS",
            "role": "batter",
            "jersey_number": 12,
            "throws": "R",
            "bats": "S",
            "vitals": {},
            "ratings": {"power": 80, "contact": 82, "vision": 80, "speed": 75, "fielding": 85},
            "zone_xwoba": {"heart": 0.415, "chase-low": 0.0},
        },
    ]
    _write_seed_file(seed_path, base_players)

    profile_payload = {
        "players": [
            {
                "mlb_id": 592450,
                "name": "Aaron Judge",
                "source": "statcast",
                "confidence": 1.0,
                "vitals": {"strike_zone_top": 2.9, "strike_zone_bottom": 1.2},
                "zone_xwoba": [
                    {"zone": "heart", "name": "heart", "xwoba": 0.475},
                    {"zone": "chase-away", "name": "chase-away", "xwoba": 0.0},
                    {"zone": 1, "xwoba": 0.321},
                    {"zone": "middle-in", "slugging": 0.610, "slg_multiplier": 1.52},
                ],
            }
        ]
    }
    profiles_path.write_text(json.dumps(profile_payload), encoding="utf-8")

    real_db_path = db.DB_PATH
    real_db_before = real_db_path.read_bytes() if real_db_path.exists() else None

    monkeypatch.setattr(seed, "SEED_DATA_PATH", seed_path)
    monkeypatch.setattr(seed, "STATCAST_PROFILES_PATH", profiles_path)
    monkeypatch.setattr(db, "DB_PATH", temp_db)
    monkeypatch.setattr(seed, "DB_PATH", temp_db)

    roster_store.clear()
    try:
        seed.run_seed(fresh=True, season=2026)

        judge = db.get_player(201, season=2026)
        assert judge is not None
        assert judge.get_strike_zone_bounds() == (1.778, 3.523)
        assert judge.zone_xwoba == {
            "heart": 0.475,
            "chase-away": 0.0,
            "upper-in": 0.321,
        }
        assert "middle-in" not in judge.zone_xwoba

        legacy_list = db.get_player(202, season=2026)
        assert legacy_list is not None
        assert legacy_list.zone_xwoba == {}

        legacy_dict = db.get_player(203, season=2026)
        assert legacy_dict is not None
        assert legacy_dict.zone_xwoba == {}

        dict_xwoba = db.get_player(204, season=2026)
        assert dict_xwoba is not None
        assert dict_xwoba.zone_xwoba == {"heart": 0.415, "chase-low": 0.0}
    finally:
        roster_store.clear()

    if real_db_before is None:
        assert not real_db_path.exists()
    else:
        assert real_db_path.read_bytes() == real_db_before


# ─── Statcast pandas pipeline tests (guarded with importorskip) ───────────────


def _base_raw_row(**overrides):
    row = {
        "game_date": "2026-05-01",
        "pitcher": 900001,
        "batter": 900101,
        "pitch_type": "FF",
        "release_speed": 95.0,
        "plate_x": 0.0,
        "plate_z": 2.5,
        "pfx_x": -0.5,
        "pfx_z": 1.4,
        "zone": 5,
        "description": "hit_into_play",
        "stand": "R",
        "p_throws": "R",
        "balls": 0,
        "strikes": 0,
        "events": "field_out",
    }
    row.update(overrides)
    return row


def test_normalize_statcast_extracts_xwoba_and_preserves_zero():
    pd = pytest.importorskip("pandas")
    from scripts.statcast.normalize import normalize_statcast_with_report
    from scripts.statcast.schema import CANONICAL_COLUMNS, RAW_OPTIONAL_COLUMNS

    assert "estimated_woba_using_speedangle" in RAW_OPTIONAL_COLUMNS
    assert "woba_value" in RAW_OPTIONAL_COLUMNS
    assert "xwoba" in CANONICAL_COLUMNS

    df = pd.DataFrame(
        [
            # Explicit 0.0 estimated_woba_using_speedangle must NOT fall back to woba_value.
            _base_raw_row(estimated_woba_using_speedangle=0.0, woba_value=0.900),
            # Missing estimated_woba_using_speedangle falls back to 0.0 woba_value.
            _base_raw_row(
                description="swinging_strike",
                events="strikeout",
                estimated_woba_using_speedangle=float("nan"),
                woba_value=0.0,
            ),
            # Missing estimated_woba_using_speedangle falls back to walk woba_value.
            _base_raw_row(
                description="ball",
                events="walk",
                estimated_woba_using_speedangle=float("nan"),
                woba_value=0.690,
            ),
            # Both missing -> NaN.
            _base_raw_row(
                description="ball",
                events=None,
                estimated_woba_using_speedangle=float("nan"),
                woba_value=float("nan"),
            ),
            # Out-of-bounds value (> 2.0) sanitized to NaN; 2.0 stays valid.
            _base_raw_row(estimated_woba_using_speedangle=2.0, woba_value=2.0),
            _base_raw_row(estimated_woba_using_speedangle=2.5, woba_value=0.900),
        ]
    )

    canonical, report = normalize_statcast_with_report(df)
    assert "xwoba" in canonical.columns
    assert canonical.iloc[0]["xwoba"] == pytest.approx(0.0)
    assert canonical.iloc[1]["xwoba"] == pytest.approx(0.0)
    assert canonical.iloc[2]["xwoba"] == pytest.approx(0.690)
    assert math.isnan(canonical.iloc[3]["xwoba"])
    assert canonical.iloc[4]["xwoba"] == pytest.approx(2.0)
    assert math.isnan(canonical.iloc[5]["xwoba"])
    assert report["sanitized_values"]["xwoba"] == 1


def test_batter_zone_stats_shrinks_toward_league_avg_and_preserves_zero():
    pd = pytest.importorskip("pandas")
    from scripts.statcast.features import LEAGUE_AVG_XWOBA, ZONE_NAMES, batter_zone_stats

    assert LEAGUE_AVG_XWOBA == 0.315

    rows = [
        # 25 rows in RHB lower-in with xwoba=0.500 -> shrunk toward 0.315.
        *[
            {"plate_x": -0.6, "plate_z": 1.7, "stand": "R", "xwoba": 0.500}
            for _ in range(25)
        ],
        # 5 rows in heart (below min_zone_bip=20) -> fallback to 0.315.
        *[
            {"plate_x": 0.0, "plate_z": 2.5, "stand": "R", "xwoba": 0.800}
            for _ in range(5)
        ],
        # Non-PA NaN rows in chase-high must not count toward sample_size.
        *[
            {"plate_x": 0.0, "plate_z": 3.8, "stand": "R", "xwoba": float("nan")}
            for _ in range(25)
        ],
    ]
    zones = batter_zone_stats(pd.DataFrame(rows), bats="R", min_zone_bip=20, shrink_k=25)
    assert [z["zone"] for z in zones] == list(ZONE_NAMES)

    lower_in = next(z for z in zones if z["zone"] == "lower-in")
    expected_shrunk = round((25 * 0.500 + 25 * 0.315) / 50.0, 3)
    assert lower_in["xwoba"] == expected_shrunk
    assert lower_in["observed_xwoba"] == 0.5
    assert lower_in["sample_size"] == 25
    assert lower_in["confidence"] == 1.0
    assert lower_in["source"] == "statcast"
    assert lower_in["label"] == "Hot"

    heart = next(z for z in zones if z["zone"] == "heart")
    assert heart["xwoba"] == 0.315
    assert heart["observed_xwoba"] == 0.8
    assert heart["sample_size"] == 5
    assert heart["confidence"] == pytest.approx(5 / 20.0)
    assert heart["source"] == "fallback"
    assert heart["label"] == "Neutral"

    chase_high = next(z for z in zones if z["zone"] == "chase-high")
    assert chase_high["sample_size"] == 0
    assert chase_high["xwoba"] == 0.315
    assert chase_high["source"] == "fallback"

    # Zero xwoba preserved when shrink_k=0 (no 0.050 floor).
    zero_rows = [
        {"plate_x": -0.6, "plate_z": 1.7, "stand": "R", "xwoba": 0.0}
        for _ in range(20)
    ]
    zero_zones = batter_zone_stats(
        pd.DataFrame(zero_rows), bats="R", min_zone_bip=20, shrink_k=0
    )
    zero_lower_in = next(z for z in zero_zones if z["zone"] == "lower-in")
    assert zero_lower_in["xwoba"] == 0.0
    assert zero_lower_in["observed_xwoba"] == 0.0
    assert zero_lower_in["source"] == "statcast"
    assert zero_lower_in["label"] == "Cold"


def test_build_profiles_emits_zone_xwoba_instead_of_hot_zones():
    pd = pytest.importorskip("pandas")
    from backend.engine.models.player import Player
    from scripts.statcast.features import ZONE_NAMES
    from scripts.statcast.profiles import build_profiles

    rows = [
        _base_raw_row(
            batter=900101,
            pitcher=900001,
            plate_x=-0.6,
            plate_z=1.7,
            estimated_woba_using_speedangle=0.520,
            woba_value=0.900,
            events="single",
        )
        for _ in range(6)
    ]
    roster = {
        "teams": {
            "NYY": {
                "all_players": [
                    {
                        "mlb_id": 900101,
                        "name": "Batter, Right",
                        "team": "NYY",
                        "jersey_number": "24",
                        "position": "RF",
                        "is_pitcher": False,
                        "bats": "R",
                        "throws": "R",
                        "season_stats": {"gamesPlayed": 10},
                    },
                    {
                        "mlb_id": 900102,
                        "name": "Batter, Fallback",
                        "team": "NYY",
                        "jersey_number": "25",
                        "position": "DH",
                        "is_pitcher": False,
                        "bats": "L",
                        "throws": "R",
                        "season_stats": {},
                    },
                ]
            }
        }
    }
    artifact = build_profiles(
        pd.DataFrame(rows),
        roster_data=roster,
        thresholds={"min_batter_pa": 3, "min_zone_bip": 2, "zone_shrink_k": 2},
        generated_at="2026-05-02T00:00:00+00:00",
    )
    by_name = {p["name"]: p for p in artifact["players"]}

    batter = by_name["Batter, Right"]
    assert "zone_xwoba" in batter
    assert "hot_zones" not in batter
    assert [z["zone"] for z in batter["zone_xwoba"]] == list(ZONE_NAMES)
    hydrated = Player.from_dict(batter)
    assert len(hydrated.zone_xwoba) == 13
    assert hydrated.zone_xwoba["lower-in"] > 0.315

    fallback_batter = by_name["Batter, Fallback"]
    assert "zone_xwoba" in fallback_batter
    assert "hot_zones" not in fallback_batter
    assert len(fallback_batter["zone_xwoba"]) == 13
