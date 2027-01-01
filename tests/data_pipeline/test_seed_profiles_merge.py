"""Contract tests: generated profiles -> Player -> seed.py -> SQLite -> RosterStore/payloads."""

import copy
import json
from pathlib import Path

import pytest

import backend.database.db as db
import backend.database.seed as seed
from backend.database.roster_store import roster_store
from backend.engine.game_engine.main import GameEngine
from backend.engine.game_engine.serialization.arsenal_payload import build_arsenal_payload
from backend.engine.game_engine.serialization.state_payload import build_state_payload
from backend.engine.models.player import Player
from scripts.statcast.profiles import build_profiles


def _make_profile_artifact(savant_raw, test_roster, low_thresholds, seed_players):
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
    artifact = build_profiles(
        savant_raw,
        roster_data=roster,
        seed_players=seed_players,
        thresholds=low_thresholds,
        generated_at="2026-05-02T00:00:00+00:00",
    )
    by_name = {p["name"]: p for p in artifact["players"]}
    righty = by_name["Righty, Test"]

    # Use the generated statcast pitcher profile as a statcast override for the
    # curated Nolan McLean seed record.
    override = copy.deepcopy(righty)
    override["name"] = "Nolan McLean"
    override["team"] = "NYM"
    override["id"] = 101
    override["mlb_id"] = 992101
    override["source"] = "statcast"
    for idx, profile in enumerate(artifact["players"]):
        if profile["name"] == "Nolan McLean":
            artifact["players"][idx] = override

    # A fallback profile for an existing curated batter must not overwrite seed data.
    judge_base = next(p for p in seed_players if p["name"] == "Aaron Judge")
    fallback_judge = copy.deepcopy(judge_base)
    fallback_judge["source"] = "fallback"
    fallback_judge["ratings"] = {"power": 10, "contact": 10, "vision": 10, "speed": 10, "fielding": 10}
    fallback_judge["fallback_reasons"] = ["insufficient_pa_sample"]
    fallback_judge["confidence"] = 0.0
    fallback_judge["sample_size"] = {"pa": 0}
    artifact["players"].append(fallback_judge)
    return artifact


def test_merge_preserves_seed_identity_and_fallback_paths(
    savant_raw, test_roster, low_thresholds, seed_players
):
    artifact = _make_profile_artifact(savant_raw, test_roster, low_thresholds, seed_players)
    merged = seed.merge_players_seed(seed_players, artifact["players"])
    assert len(merged) == len(seed_players) + 4  # 4 new test players (McLean/Judge matched)

    mclean = next(p for p in merged if p["name"] == "Nolan McLean")
    assert mclean["id"] == 101  # base identity preserved
    assert mclean["team"] == "NYM"
    assert mclean["profile_source"] == "statcast"
    assert mclean["ratings"]["velocity_rating"] == pytest.approx(92.0, abs=0.2)
    assert len(mclean["arsenal"]) == 4
    assert any(a["statcast"]["whiff_pct"] == 50.0 for a in mclean["arsenal"])
    assert "games" in mclean["season_stats"]

    judge = next(p for p in merged if p["name"] == "Aaron Judge")
    assert judge["ratings"]["power"] == 99  # fallback profile did not overwrite
    assert judge["profile_source"] == "fallback"

    righty = next(p for p in merged if p["name"] == "Righty, Test")
    assert righty["id"] == 900001
    assert righty["team"] == "NYY"
    assert righty["arsenal"]

    # Base seed list was not mutated in place.
    assert next(p for p in seed_players if p["name"] == "Nolan McLean")["id"] == 101
    assert next(p for p in seed_players if p["name"] == "Aaron Judge")["ratings"]["power"] == 99
    assert "profile_source" not in next(p for p in seed_players if p["name"] == "Nolan McLean")


def test_load_players_seed_default_unchanged_and_explicit_profiles(
    tmp_path, monkeypatch, savant_raw, test_roster, low_thresholds, seed_players
):
    monkeypatch.setattr(seed, "STATCAST_PROFILES_PATH", tmp_path / "absent-profiles.json")
    seed_path = Path(seed.SEED_DATA_PATH)
    seed_bytes = seed_path.read_bytes()
    default_players = seed.load_players_seed()
    assert default_players == seed_players
    assert seed_path.read_bytes() == seed_bytes

    with pytest.raises(FileNotFoundError):
        seed.load_players_seed(profiles_path=tmp_path / "missing-profiles.json")

    artifact = _make_profile_artifact(savant_raw, test_roster, low_thresholds, seed_players)
    profile_path = tmp_path / "profiles.json"
    profile_path.write_text(json.dumps(artifact), encoding="utf-8")
    merged_players = seed.load_players_seed(profiles_path=profile_path)
    assert len(merged_players) == len(seed_players) + 4
    assert seed_path.read_bytes() == seed_bytes
    assert seed.load_players_seed() == seed_players


def test_seed_profiles_into_temp_sqlite_and_hydrate_payloads(
    tmp_path, monkeypatch, savant_raw, test_roster, low_thresholds, seed_players
):
    artifact = _make_profile_artifact(savant_raw, test_roster, low_thresholds, seed_players)
    profile_path = tmp_path / "profiles.json"
    profile_path.write_text(json.dumps(artifact), encoding="utf-8")

    real_db_path = Path(db.DB_PATH)
    real_db_before = real_db_path.read_bytes() if real_db_path.exists() else None

    temp_db = tmp_path / "mlb.db"
    monkeypatch.setattr(db, "DB_PATH", temp_db)
    monkeypatch.setattr(seed, "DB_PATH", temp_db)

    roster_store.clear()
    try:
        seed.run_seed(fresh=True, season=2026, profiles_path=profile_path)
        assert temp_db.exists()

        roster_store.warmup(season=2026)
        mclean = roster_store.get_player(101, season=2026)
        assert mclean is not None
        assert mclean.name == "Nolan McLean"
        assert mclean.is_pitcher
        assert mclean.get_rating("Velocity") == pytest.approx(92.0, abs=0.2)
        assert len(mclean.pitch_arsenal) == 4
        assert mclean.get_pitch_fast("4SFB") is not None
        assert mclean.release_point_ft["x"] < 0

        arsenal_payload = build_arsenal_payload(mclean)
        assert len(arsenal_payload) == 4
        ff = next(p for p in arsenal_payload if p["id"] == "4SFB")
        assert ff["statcast"]["whiff_pct"] == 50.0
        assert ff["velocity_mph"] == pytest.approx(96.1, abs=0.2)
        assert ff["velocity_display"].endswith("mph")
        assert ff["statcast"]["stuff_plus"] > 0

        righty = roster_store.get_player(900001, season=2026)
        assert righty is not None and righty.name == "Righty, Test"
        assert righty.is_pitcher and len(righty.pitch_arsenal) == 4
        assert build_arsenal_payload(righty)[0]["statcast"]["whiff_pct"] >= 0

        judge = roster_store.get_player(201, season=2026)
        assert judge is not None and judge.get_rating("Power") == 99.0

        batter = roster_store.get_player(900101, season=2026)
        assert batter is not None and not batter.is_pitcher
        assert len(batter.zone_xwoba) == 13
        assert "lower-in" in batter.zone_xwoba
        assert batter.get_rating("Fielding") == 65.0

        yankees_roster = db.get_team_roster("New York Yankees", season=2026)
        ids = {p["id"] for p in yankees_roster}
        assert {201, 900001, 900101}.issubset(ids)

        # State payload built from hydrated temp-DB rosters exposes generated arsenal/zone_xwoba.
        home = roster_store.get_roster("New York Yankees", season=2026, clone=True)
        away = roster_store.get_roster("New York Mets", season=2026, clone=True)
        engine = GameEngine(home, away, home["team_name"], away["team_name"], seed=42)
        state = build_state_payload(engine)
        assert state["current_pitcher"]["arsenal"]
        assert all("statcast" in item for item in state["current_pitcher"]["arsenal"])
        assert len(state["current_batter"]["zone_xwoba"]) == 13

        # Player.from_dict contract on a generated profile record.
        player = Player.from_dict(
            next(p for p in artifact["players"] if p["name"] == "Righty, Test")
        )
        assert player.is_pitcher
        assert player.get_pitch("4-Seam Fastball") is not None
        assert player.get_pitch_fast("4SFB") is not None
    finally:
        roster_store.clear()

    if real_db_before is None:
        assert not real_db_path.exists()
    else:
        assert real_db_path.read_bytes() == real_db_before
    assert Path(seed.SEED_DATA_PATH).exists()
