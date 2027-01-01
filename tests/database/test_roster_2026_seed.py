"""Authoritative 2026 roster seed, generator, hydration, and migration tests."""

import json
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import backend.database.db as db_module  # noqa: E402
import backend.database.seed as seed_module  # noqa: E402
from backend.database.roster_store import roster_store  # noqa: E402
from backend.engine.game_engine.serialization.arsenal_payload import build_arsenal_payload  # noqa: E402
from backend.engine.models.player import Player  # noqa: E402
from scripts.build_seed_2026 import (  # noqa: E402
    DEFAULT_CURATED,
    DEFAULT_OUT,
    DEFAULT_SNAPSHOT,
    build_roster_seed,
    write_seed,
)

SNAPSHOT_PATH = Path(DEFAULT_SNAPSHOT)
ACTIVE_SEED_PATH = Path(DEFAULT_OUT)
TEAM_ORDER = ("NYM", "NYY")


def _snapshot():
    with open(SNAPSHOT_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _active_seed():
    with open(ACTIVE_SEED_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _norm(name):
    return " ".join(str(name or "").strip().lower().split())


def test_committed_2026_seed_is_deterministic_and_matches_snapshot(tmp_path):
    first = build_roster_seed(SNAPSHOT_PATH, DEFAULT_CURATED)
    second = build_roster_seed(SNAPSHOT_PATH, DEFAULT_CURATED)
    assert first == second

    out_a = write_seed(first, tmp_path / "a.json")
    out_b = write_seed(second, tmp_path / "b.json")
    assert out_a.read_bytes() == out_b.read_bytes()
    assert ACTIVE_SEED_PATH.read_bytes() == out_a.read_bytes()

    snapshot = _snapshot()
    seed = _active_seed()
    assert seed["version"] == "2026-40man-2026-11-17"
    assert seed["source_snapshot_fetched_at"] == snapshot["fetched_at"]
    assert seed["roster_counts"] == {"NYM": 40, "NYY": 34}
    assert len(seed["players"]) == 74
    assert len(seed["curated_overrides"]) == 8

    by_mlb_id = {p["mlb_id"]: p for p in seed["players"]}
    assert len(by_mlb_id) == 74
    assert len({p["id"] for p in seed["players"]}) == 74

    for abbr in TEAM_ORDER:
        raw_team = snapshot["teams"][abbr]["all_players"]
        expected_ids = {int(p["mlb_id"]) for p in raw_team}
        actual = [p for p in seed["players"] if p["team"] == abbr]
        assert {p["mlb_id"] for p in actual} == expected_ids
        assert len(actual) == len(raw_team)

        snapshot_by_id = {int(p["mlb_id"]): p for p in raw_team}
        for player in actual:
            raw = snapshot_by_id[player["mlb_id"]]
            assert player["name"] == raw["name"]
            assert player["throws"] == str(raw["throws"]).upper()[:1]
            assert player["bats"] == str(raw["bats"]).upper()[:1]
            if str(raw["jersey_number"]).isdigit():
                assert player["jersey_number"] == int(raw["jersey_number"])
            else:
                assert isinstance(player["jersey_number"], int)
            if raw["is_pitcher"]:
                assert player["position"] in ("SP", "RP")
                assert player["role"] in ("starter", "bullpen")
                assert player["motion_bio"]["arm_slot"] in (
                    "THREE_QUARTERS",
                    "OVER_THE_TOP",
                    "OVER_TOP",
                    "SIDEARM",
                    "SUBMARINE",
                )
            else:
                assert player["role"] == "batter"
                assert player["position"] == raw["position"]

            assert isinstance(player["vitals"], dict)
            assert player["vitals"].get("height")
            assert "season_stats" in player and isinstance(player["season_stats"], dict)
            for stat_val in player["season_stats"].values():
                assert isinstance(stat_val, (int, float))
                assert not isinstance(stat_val, bool)

    # Curated profiles merged onto official 2026 identity.
    mclean = next(p for p in seed["players"] if p["name"] == "Nolan McLean")
    assert mclean["team"] == "NYM" and mclean["jersey_number"] == 26
    assert mclean["id"] == 101 and mclean["mlb_id"] == 690997
    assert mclean["ratings"]["velocity_rating"] == 98
    assert len(mclean["arsenal"]) == 4
    assert mclean["season_stats"]["era"] == 3.16

    soto = next(p for p in seed["players"] if p["name"] == "Juan Soto")
    assert soto["team"] == "NYM" and soto["position"] == "LF" and soto["id"] == 202

    judge = next(p for p in seed["players"] if p["name"] == "Aaron Judge")
    assert judge["team"] == "NYY" and judge["ratings"]["power"] == 99
    assert judge["season_stats"]["games"] == 66

    names = {p["name"] for p in seed["players"]}
    assert "Gleyber Torres" not in names
    assert "Pete Alonso" not in names
    assert "Bo Bichette" in names  # derived 2026 NYM roster player


def test_seed_profiles_have_complete_engine_schema():
    seed = _active_seed()
    for abbr in TEAM_ORDER:
        team_players = [p for p in seed["players"] if p["team"] == abbr]
        pitchers = [p for p in team_players if p["position"] in ("SP", "RP")]
        starters = [p for p in pitchers if p["position"] == "SP" and p["role"] == "starter"]
        bullpen = [p for p in pitchers if p["position"] == "RP" and p["role"] == "bullpen"]
        batters = [p for p in team_players if p["role"] == "batter"]
        assert len(starters) == 5
        assert len(bullpen) >= 5
        assert len(batters) >= 9

        for pitcher in pitchers:
            ratings = pitcher["ratings"]
            for key in (
                "velocity_rating",
                "break_rating",
                "arm_strength",
                "control",
                "stamina",
                "composure",
                "consistency",
            ):
                assert key in ratings, f"{pitcher['name']} missing rating {key}"
            assert ratings["stamina"] >= 70
            assert ratings["composure"] >= 70
            assert ratings["consistency"] >= 70

            motion = pitcher["motion_bio"]
            assert motion["arm_slot_angle_deg"] > 0
            release = motion["release_point_ft"]
            if pitcher["throws"] == "R":
                assert release["x"] < 0
            else:
                assert release["x"] > 0
            assert release["y"] > 50 and release["z"] > 4

            arsenal = pitcher["arsenal"]
            assert len(arsenal) >= 2
            ids = {p["id"] for p in arsenal}
            assert len(ids) == len(arsenal)
            for entry in arsenal:
                assert entry["id"] and entry["name"]
                assert entry["category"] in ("FASTBALL", "BREAKING", "OFF_SPEED")
                assert "–" in entry["velocity_display"]
                assert entry["velocity_min_mph"] <= entry["velocity_mph"] <= entry["velocity_max_mph"]
                assert entry["command"] > 0
                if "control_rating" in entry:
                    assert entry["control_rating"] > 0
                assert entry["max_radius_inches"] > 0 and entry["sigma"] > 0
                if "spin_rpm" in entry:
                    assert entry["spin_rpm"] == entry["spin_rate_rpm"]
                assert 0 <= entry["spin_axis_deg"] < 360
                assert isinstance(entry["tunnel_partners"], list)
                for partner in entry["tunnel_partners"]:
                    assert partner in ids and partner != entry["id"]

        for batter in batters:
            for key in ("power", "contact", "vision", "speed", "fielding"):
                assert 0 <= batter["ratings"][key] <= 100
            assert isinstance(batter["hot_zones"], list)
            assert isinstance(batter["live_game_stats"], dict)


def test_player_hydration_for_curated_and_derived_players():
    seed = _active_seed()
    derived_pitcher = next(
        p for p in seed["players"]
        if p["team"] == "NYY" and p["position"] == "RP" and p["name"] == "Chase Hampton"
    )
    derived_batter = next(p for p in seed["players"] if p["name"] == "Bo Bichette")

    for record in (derived_pitcher, derived_batter):
        player = Player.from_dict(record)
        assert player.name == record["name"]
        assert player.team == record["team"]
        assert player.jersey_number == record["jersey_number"]
        assert bool(player.is_pitcher) == (record["position"] in ("SP", "RP"))
        assert player.get_height_inches() is not None
        if player.is_pitcher:
            assert player.pitch_arsenal
            assert player.get_pitch_fast("4SFB") is not None
            assert player.get_pitch_fast("Slider") is not None
            payload = build_arsenal_payload(player)
            assert len(payload) >= 2
            assert all("velocity_display" in item for item in payload)
        else:
            from backend.engine.batting_engine.batter_info.batters import normalize_zone_xwoba
            zones = player.zone_xwoba or normalize_zone_xwoba(None)
            assert len(zones) == 13


def test_team_seed_counts_and_legacy_ids_in_temp_sqlite(tmp_path, monkeypatch):
    temp_db = tmp_path / "mlb.db"
    monkeypatch.setattr(db_module, "DB_PATH", temp_db)
    monkeypatch.setattr(seed_module, "DB_PATH", temp_db)
    roster_store.clear()
    try:
        seed_module.run_seed(fresh=True, season=2026)
        assert temp_db.exists()
        assert seed_module.is_seed_current(season=2026)

        snapshot = _snapshot()
        for team_name, abbr in (("New York Mets", "NYM"), ("New York Yankees", "NYY")):
            roster = db_module.get_team_roster(team_name, season=2026)
            expected = snapshot["teams"][abbr]["all_players"]
            assert len(roster) == len(expected)
            assert {p["name"] for p in roster} == {p["name"] for p in expected}
            by_name = {p["name"]: p for p in roster}
            for raw in expected:
                p = by_name[raw["name"]]
                assert p["team"] == abbr
                if str(raw["jersey_number"]).isdigit():
                    assert p["jersey_number"] == int(raw["jersey_number"])
                assert p["throws"] == str(raw["throws"]).upper()[:1]
                assert p["bats"] == str(raw["bats"]).upper()[:1]

        roster_store.warmup(season=2026)
        mets = roster_store.get_roster("New York Mets", season=2026)
        yankees = roster_store.get_roster("New York Yankees", season=2026)
        assert len(mets["all_players"]) == 40
        assert len(yankees["all_players"]) == 34
        assert len(mets["position_players"]) == 16
        assert len(yankees["position_players"]) == 17
        assert len(mets["pitchers"]["starters"]) == 5
        assert len(yankees["pitchers"]["starters"]) == 5
        assert len(mets["pitchers"]["bullpen"]) >= 5
        assert len(yankees["pitchers"]["bullpen"]) >= 5

        for roster in (mets, yankees):
            lineup = roster["position_players"][:9]
            assert [p.batting_order for p in lineup] == list(range(1, 10))
            assert all(p.batting_order >= 10 for p in roster["position_players"][9:])
            all_names = {p.name for p in roster["all_players"]}
            assert "Gleyber Torres" not in all_names
            assert "Pete Alonso" not in all_names

        # Legacy aliases resolve to the 2026 authoritative players.
        expected_legacy = {
            1: ("Nolan McLean", 101),
            2: ("Aaron Judge", 201),
            3: ("Juan Soto", 202),
            4: ("Giancarlo Stanton", 203),
            5: ("Giancarlo Stanton", 203),
            6: ("Francisco Lindor", 301),
            7: ("Francisco Lindor", 301),
            8: ("Gerrit Cole", 401),
            9: ("Kodai Senga", 102),
        }
        for legacy_id, (name, authoritative_id) in expected_legacy.items():
            player = db_module.get_player(legacy_id, season=2026)
            assert player is not None, f"Legacy ID {legacy_id} unresolved"
            assert player.name == name
            assert player.id == authoritative_id

        mclean = db_module.get_player(101, season=2026)
        assert mclean.team == "NYM"
        assert mclean.jersey_number == 26
        assert mclean.vitals.get("height") == "6' 2\""
        assert mclean.vitals.get("strike_zone_top") == pytest.approx(3.299)
        assert mclean.season_stats["era"] == 3.16

        # Hydrated derived players work through the Arsenal payload serializer.
        raw_pitcher = next(
            p for p in db_module.get_team_roster("New York Yankees", season=2026)
            if p["position"] == "RP"
        )
        hydrated = Player.from_dict(raw_pitcher)
        payload = build_arsenal_payload(hydrated)
        assert len(payload) >= 2
        assert all("statcast" in item for item in payload)
    finally:
        roster_store.clear()


def test_seed_version_migration_detects_stale_database_and_reseeds(tmp_path, monkeypatch):
    temp_db = tmp_path / "stale.db"
    monkeypatch.setattr(db_module, "DB_PATH", temp_db)
    monkeypatch.setattr(seed_module, "DB_PATH", temp_db)
    monkeypatch.delenv("AUTO_SEED", raising=False)

    seed_module.run_seed(fresh=True, season=2026)
    assert seed_module.is_seed_current(season=2026)

    # Simulate an old database: stale seed checksum + departed curated player.
    db_module.add_player(
        id=199,
        name="Gleyber Torres",
        team="NYY",
        team_name="New York Yankees",
        position="2B",
        jersey_number=25,
        role="batter",
        ratings={"power": 78, "contact": 82, "vision": 80, "speed": 70, "fielding": 79},
        season_stats={},
        live_game_stats={},
        season=2026,
    )
    db_module.set_metadata("seed_checksum", "stale-checksum")
    assert not seed_module.is_seed_current(season=2026)

    from backend.api.app import create_app

    roster_store.clear()
    try:
        app = create_app()
        assert app is not None
        assert seed_module.is_seed_current(season=2026)
        with sqlite3.connect(temp_db) as conn:
            total = conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
            stale = conn.execute("SELECT COUNT(*) FROM players WHERE id = 199").fetchone()[0]
            checksum = conn.execute(
                "SELECT value FROM metadata WHERE key = 'seed_checksum'"
            ).fetchone()[0]
        assert total == 74
        assert stale == 0
        assert checksum == seed_module.active_seed_identity()["checksum"]

        # Second startup must not reseed again.
        with sqlite3.connect(temp_db) as conn:
            before = conn.execute(
                "SELECT value FROM metadata WHERE key = 'seed_checksum'"
            ).fetchone()[0]
        roster_store.clear()
        create_app()
        with sqlite3.connect(temp_db) as conn:
            after = conn.execute(
                "SELECT value FROM metadata WHERE key = 'seed_checksum'"
            ).fetchone()[0]
        assert after == before
    finally:
        roster_store.clear()


def test_auto_seed_opt_out_leaves_stale_database_untouched(tmp_path, monkeypatch):
    temp_db = tmp_path / "stale.db"
    monkeypatch.setattr(db_module, "DB_PATH", temp_db)
    monkeypatch.setattr(seed_module, "DB_PATH", temp_db)
    monkeypatch.setenv("AUTO_SEED", "0")

    seed_module.run_seed(fresh=True, season=2026)
    db_module.set_metadata("seed_checksum", "stale-checksum")
    roster_store.clear()
    try:
        from backend.api.app import create_app

        create_app()
        assert db_module.get_metadata("seed_checksum") == "stale-checksum"
    finally:
        roster_store.clear()
