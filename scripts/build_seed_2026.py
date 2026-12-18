#!/usr/bin/env python3
"""
Build the authoritative 2026 MLB roster seed from the committed Stats API
40-man snapshot plus curated gameplay profiles.

Inputs:
  backend/database/latest_rosters.json  (official 2026 40-man snapshot)
  backend/database/seed_data.json       (curated gameplay profiles/overrides)

Output:
  backend/database/seed_data_2026.json  (full NYM/NYY 2026 rosters)

Deterministic, offline, stdlib-only. Matched curated players keep their tuned
ratings/arsenal/motion_bio/hot_zones/traits/live_game_stats, while identity,
bio vitals, and 2026 season stats come from the snapshot. All other players get
deterministic derived ratings and complete engine-compatible profiles.
"""

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT = ROOT_DIR / "backend" / "database" / "latest_rosters.json"
DEFAULT_CURATED = ROOT_DIR / "backend" / "database" / "seed_data.json"
DEFAULT_OUT = ROOT_DIR / "backend" / "database" / "seed_data_2026.json"

TEAM_ORDER = ("NYM", "NYY")  # preserves team IDs: NYM=1, NYY=2
TEAM_FULL_NAMES = {
    "NYM": "New York Mets",
    "NYY": "New York Yankees",
}

POSITION_FIELDING_BASE = {
    "C": 73.0,
    "1B": 62.0,
    "2B": 70.0,
    "3B": 68.0,
    "SS": 75.0,
    "LF": 65.0,
    "CF": 74.0,
    "RF": 68.0,
    "OF": 68.0,
    "DH": 48.0,
}


def _normalize_name(name: Any) -> str:
    return " ".join(str(name or "").strip().lower().split())


def _num(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else default
    text = str(value).strip()
    if text in ("", "-", "--", "N/A", "null", "None"):
        return default
    if text.startswith("."):
        text = "0" + text
    elif text.startswith("-."):
        text = "-0" + text[2:]
    try:
        v = float(text)
    except ValueError:
        return default
    return v if math.isfinite(v) else default


def _int_stat(value: Any, default: int = 0) -> int:
    v = _num(value, None)
    return int(round(v)) if v is not None else default


def _round(value: float, digits: int = 1) -> float:
    return round(float(value), digits)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _jersey_int(value: Any, fallback: int) -> int:
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    return int(fallback)


def _clean_float(value: Any, digits: int = 4) -> Optional[float]:
    v = _num(value, None)
    if v is None:
        return None
    return round(v, digits)


def _map_season_stats(raw_stats: Any, is_pitcher: bool) -> Dict[str, Any]:
    """Maps Stats API 2026 season stats into seed snake_case numeric fields."""
    if not isinstance(raw_stats, dict) or not raw_stats:
        return {}

    def ga(src: str, dst: str, digits: int = 4, integer: bool = False) -> None:
        if src not in raw_stats:
            return
        value = raw_stats.get(src)
        if value is None or str(value).strip() == "":
            return
        if integer:
            out[dst] = _int_stat(value)
        else:
            cleaned = _clean_float(value, digits)
            if cleaned is not None:
                out[dst] = cleaned

    out: Dict[str, Any] = {}
    ga("gamesPlayed", "games", integer=True)
    ga("gamesStarted", "games_started", integer=True)
    ga("gamesPitched", "games_pitched", integer=True)
    ga("gamesFinished", "games_finished", integer=True)
    ga("atBats", "at_bats", integer=True)
    ga("plateAppearances", "plate_appearances", integer=True)
    ga("runs", "runs", integer=True)
    ga("doubles", "doubles", integer=True)
    ga("triples", "triples", integer=True)
    ga("homeRuns", "home_runs", integer=True)
    ga("rbi", "rbis", integer=True)
    ga("strikeOuts", "strikeouts", integer=True)
    ga("baseOnBalls", "walks_allowed" if is_pitcher else "walks", integer=True)
    ga("intentionalWalks", "intentional_walks", integer=True)
    ga("hitByPitch", "hit_by_pitch" if not is_pitcher else "hit_batters", integer=True)
    ga("stolenBases", "stolen_bases", integer=True)
    ga("caughtStealing", "caught_stealing", integer=True)
    ga("groundIntoDoublePlay", "ground_into_double_play", integer=True)
    ga("sacBunts", "sac_bunts", integer=True)
    ga("sacFlies", "sac_flies", integer=True)
    ga("leftOnBase", "left_on_base", integer=True)
    ga("totalBases", "total_bases", integer=True)
    ga("avg", "avg")
    ga("obp", "obp")
    ga("slg", "slg")
    ga("ops", "ops")
    ga("babip", "babip")
    ga("numberOfPitches", "pitches_seen" if not is_pitcher else "pitches_thrown", integer=True)
    ga("groundOuts", "ground_outs", integer=True)
    ga("airOuts", "air_outs", integer=True)

    if is_pitcher:
        ga("hits", "hits_allowed", integer=True)
        ga("runs", "runs_allowed", integer=True)
        ga("homeRuns", "home_runs_allowed", integer=True)
        ga("earnedRuns", "earned_runs", integer=True)
        ga("wins", "wins", integer=True)
        ga("losses", "losses", integer=True)
        ga("saves", "saves", integer=True)
        ga("saveOpportunities", "save_opportunities", integer=True)
        ga("holds", "holds", integer=True)
        ga("blownSaves", "blown_saves", integer=True)
        ga("battersFaced", "batters_faced", integer=True)
        ga("outs", "outs", integer=True)
        ga("strikes", "strikes", integer=True)
        ga("completeGames", "complete_games", integer=True)
        ga("shutouts", "shutouts", integer=True)
        ga("balks", "balks", integer=True)
        ga("wildPitches", "wild_pitches", integer=True)
        ga("pickoffs", "pickoffs", integer=True)
        ga("era", "era", digits=2)
        ga("whip", "whip", digits=3)
        ga("inningsPitched", "innings_pitched", digits=1)
        ga("strikeoutsPer9Inn", "strikeouts_per_9", digits=2)
        ga("walksPer9Inn", "walks_per_9", digits=2)
        ga("hitsPer9Inn", "hits_per_9", digits=2)
        ga("homeRunsPer9", "home_runs_per_9", digits=2)
        if "strikes" in out and "pitches_thrown" in out:
            out["balls"] = max(0, int(out["pitches_thrown"]) - int(out["strikes"]))
        # Keep the seed's batter-like stat names too where they map naturally.
        if "hits_allowed" in out:
            out["hits"] = out["hits_allowed"]
    else:
        if "hits" not in out and "hits" in raw_stats:
            ga("hits", "hits", integer=True)

    return out


def _raw_stat(stats: Dict[str, Any], *keys: str, default: float = 0.0) -> float:
    for key in keys:
        if key in stats:
            value = _num(stats.get(key), None)
            if value is not None:
                return value
    return default


def _extract_vitals(raw: Dict[str, Any], team_abbr: str, throws: str, bats: str) -> Dict[str, Any]:
    vitals = {
        "height": raw.get("height") or "",
        "weight": raw.get("weight") or 0,
        "current_age": raw.get("current_age"),
        "strike_zone_top": raw.get("strike_zone_top"),
        "strike_zone_bottom": raw.get("strike_zone_bottom"),
        "position_name": raw.get("position_name") or raw.get("position") or "",
        "position_type": raw.get("position_type") or "",
        "status": raw.get("status") or "Active",
        "mlb_id": raw.get("mlb_id"),
        "team": TEAM_FULL_NAMES.get(team_abbr, team_abbr),
        "throws": throws,
        "bats": bats,
    }
    return {k: v for k, v in vitals.items() if v is not None}


def _derive_batter_ratings(raw_stats: Dict[str, Any], position: str) -> Dict[str, Any]:
    games = max(0.0, _raw_stat(raw_stats, "gamesPlayed", default=0.0))
    at_bats = max(0.0, _raw_stat(raw_stats, "atBats", default=0.0))
    walks = max(0.0, _raw_stat(raw_stats, "baseOnBalls", default=0.0))
    hbp = max(0.0, _raw_stat(raw_stats, "hitByPitch", default=0.0))
    strikeouts = max(0.0, _raw_stat(raw_stats, "strikeOuts", default=0.0))
    home_runs = max(0.0, _raw_stat(raw_stats, "homeRuns", default=0.0))
    plate_appearances = _raw_stat(raw_stats, "plateAppearances", default=0.0)
    if plate_appearances <= 0:
        plate_appearances = at_bats + walks + hbp
    avg = _raw_stat(raw_stats, "avg", default=-1.0)
    if avg < 0:
        hits = _raw_stat(raw_stats, "hits", default=0.0)
        avg = (hits / at_bats) if at_bats > 0 else 0.240
    slg = _raw_stat(raw_stats, "slg", default=-1.0)
    if slg < 0:
        singles = max(0.0, _raw_stat(raw_stats, "hits", default=0.0) - _raw_stat(raw_stats, "doubles", default=0.0) - _raw_stat(raw_stats, "triples", default=0.0) - home_runs)
        total_bases = singles + 2 * _raw_stat(raw_stats, "doubles", default=0.0) + 3 * _raw_stat(raw_stats, "triples", default=0.0) + 4 * home_runs
        slg = (total_bases / at_bats) if at_bats > 0 else 0.380
    k_pct = (100.0 * strikeouts / plate_appearances) if plate_appearances > 0 else 22.0
    bb_pct = (100.0 * walks / plate_appearances) if plate_appearances > 0 else 8.0
    hr_rate = home_runs / max(1.0, plate_appearances) * 600.0

    contact = _clamp(48.0 + (avg - 0.230) * 210.0 - (k_pct - 22.0) * 0.7, 40.0, 90.0)
    power = _clamp(44.0 + (slg - 0.360) * 140.0 + max(-8.0, min(18.0, (hr_rate - 15.0) * 0.7)), 35.0, 92.0)
    vision = _clamp(52.0 + (bb_pct - 8.0) * 2.2 - (k_pct - 22.0) * 0.65, 40.0, 90.0)

    stolen = max(0.0, _raw_stat(raw_stats, "stolenBases", default=0.0))
    if games > 0:
        sb_rate = stolen / games * 162.0
        speed = _clamp(52.0 + sb_rate * 1.0, 42.0, 90.0)
    else:
        speed = 60.0
    if position in ("CF", "SS", "2B"):
        speed = _clamp(speed + 3.0, 42.0, 90.0)
    fielding = _clamp(POSITION_FIELDING_BASE.get(position, 65.0), 45.0, 85.0)
    if games <= 0:
        fielding = 62.0
    return {
        "power": _round(power, 1),
        "contact": _round(contact, 1),
        "vision": _round(vision, 1),
        "speed": _round(speed, 1),
        "fielding": _round(fielding, 1),
    }


def _pitch_entry(
    pitch_id: str,
    name: str,
    category: str,
    usage: float,
    velocity: float,
    command: float,
    break_rating: float,
    max_radius: float,
    spin: int,
    spin_axis: float,
    hb: float,
    ivb: float,
    tunnel_partners: List[str],
) -> Dict[str, Any]:
    vmin = velocity - 2.0
    vmax = velocity + 2.0
    return {
        "id": pitch_id,
        "name": name,
        "category": category,
        "usage_pct": round(usage, 3),
        "velocity_mph": round(velocity, 1),
        "velocity_min_mph": round(vmin, 1),
        "velocity_max_mph": round(vmax, 1),
        "velocity_display": f"{round(vmin)}–{round(vmax)} mph",
        "command": round(command, 1),
        "control_rating": round(command, 1),
        "break_rating": round(break_rating, 1),
        "max_radius_inches": round(max_radius, 3),
        "sigma": round((max_radius / 12.0) / 2.5, 4),
        "spin_rpm": int(spin),
        "spin_rate_rpm": int(spin),
        "spin_axis_deg": round(spin_axis, 1),
        "horizontal_break_in": round(hb, 2),
        "induced_vertical_break_in": round(ivb, 2),
        "tunnel_partners": list(tunnel_partners),
    }


def _derive_pitcher_profile(
    raw_stats: Dict[str, Any],
    throws: str,
    role: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, float], Dict[str, Any]]:
    hand = "L" if throws == "L" else "R"
    k9 = _raw_stat(raw_stats, "strikeoutsPer9Inn", default=8.4)
    bb9 = _raw_stat(raw_stats, "walksPer9Inn", default=3.3)
    velocity = _clamp(90.0 + (k9 - 8.0) * 1.1 + (1.5 if hand == "R" else 0.0), 86.0, 97.0)
    command = _clamp(79.0 + (3.2 - bb9) * 2.0, 70.0, 88.0)
    arm_angle = 48.0
    release_x = 1.8 if hand == "L" else -1.8
    motion_bio = {
        "arm_slot": "THREE_QUARTERS",
        "arm_slot_angle_deg": arm_angle,
        "release_point_ft": {"x": release_x, "y": 54.5, "z": 5.9},
    }

    fb_hb = -7.0 if hand == "R" else -6.0
    fb_axis = 210.0 if hand == "R" else 190.0
    sl_hb = 7.0 if hand == "R" else 8.5
    sl_axis = 110.0 if hand == "R" else 95.0

    if role == "starter":
        usage = (0.55, 0.25, 0.20)
        stamina = _clamp(84.0, 70.0, 95.0)
    else:
        usage = (0.60, 0.25, 0.15)
        stamina = _clamp(72.0, 70.0, 90.0)
    arsenal = [
        _pitch_entry(
            "4SFB", "Four-Seam Fastball", "FASTBALL", usage[0], velocity,
            command, 78.0, 4.5, 2350, fb_axis, fb_hb, 15.0, ["SL", "CH"],
        ),
        _pitch_entry(
            "SL", "Slider", "BREAKING", usage[1], velocity - 7.5,
            max(70.0, command - 2.0), 80.0, 4.8, 2500, sl_axis, sl_hb, 2.0,
            ["4SFB", "CH"],
        ),
        _pitch_entry(
            "CH", "Changeup", "OFF_SPEED", usage[2], velocity - 9.0,
            max(70.0, command - 3.0), 72.0, 5.0, 1800, 240.0, -11.0, 7.0,
            ["4SFB", "SL"],
        ),
    ]
    ratings = {
        "velocity_rating": _round(_clamp(55.0 + (velocity - 80.0) * 2.0, 55.0, 92.0), 1),
        "break_rating": 78.0,
        "arm_strength": _round(_clamp(57.0 + (velocity - 80.0) * 2.0, 57.0, 93.0), 1),
        "control": _round(command, 1),
        "stamina": _round(stamina, 1),
        "composure": _round(_clamp(command - 2.0, 70.0, 92.0), 1),
        "consistency": 78.0 if role == "starter" else 74.0,
    }
    return arsenal, ratings, motion_bio


def _zero_batter_live_stats() -> Dict[str, Any]:
    return {
        "at_bats": 0,
        "hits": 0,
        "home_runs": 0,
        "rbis": 0,
        "walks": 0,
        "strikeouts": 0,
        "current_line": "0-for-0",
    }


def _zero_pitcher_live_stats() -> Dict[str, Any]:
    return {
        "pitch_count": 0,
        "strikes": 0,
        "balls": 0,
        "innings_pitched": 0,
        "hits": 0,
        "earned_runs": 0,
        "walks": 0,
        "strikeouts": 0,
    }


def _validate_snapshot(snapshot: Dict[str, Any]) -> None:
    fetched_at = str(snapshot.get("fetched_at") or "")
    if not fetched_at.startswith("2026-"):
        raise ValueError(f"Expected a 2026 roster snapshot, got fetched_at={fetched_at!r}")
    teams = snapshot.get("teams")
    if not isinstance(teams, dict) or any(abbr not in teams for abbr in TEAM_ORDER):
        raise ValueError("Roster snapshot must contain both NYY and NYM teams")

    seen_ids = set()
    seen_names = set()
    for abbr in TEAM_ORDER:
        team = teams[abbr] or {}
        players = team.get("all_players")
        if not isinstance(players, list) or not players:
            raise ValueError(f"Team {abbr} has no all_players list")
        total = team.get("total_players")
        if total is not None and int(total) != len(players):
            raise ValueError(f"Team {abbr} total_players={total} but all_players has {len(players)}")
        pitchers = 0
        position_players = 0
        for raw in players:
            name = str(raw.get("name") or "").strip()
            mlb_id = raw.get("mlb_id")
            if not name or not mlb_id:
                raise ValueError(f"Team {abbr} has a player missing name/mlb_id: {raw!r}")
            if raw.get("team") and str(raw.get("team")).upper() != abbr:
                raise ValueError(f"Player {name} team mismatch: expected {abbr}, got {raw.get('team')}")
            if mlb_id in seen_ids:
                raise ValueError(f"Duplicate mlb_id in snapshot: {mlb_id} ({name})")
            key = _normalize_name(name)
            if key in seen_names:
                raise ValueError(f"Duplicate player name across roster snapshot: {name}")
            seen_ids.add(mlb_id)
            seen_names.add(key)
            if raw.get("is_pitcher"):
                pitchers += 1
            else:
                position_players += 1
        if pitchers < 5:
            raise ValueError(f"Team {abbr} needs at least 5 pitchers, found {pitchers}")
        if position_players < 9:
            raise ValueError(f"Team {abbr} needs at least 9 position players, found {position_players}")
        if team.get("pitchers_count") is not None and int(team["pitchers_count"]) != pitchers:
            raise ValueError(f"Team {abbr} pitchers_count mismatch")
        if team.get("position_players_count") is not None and int(team["position_players_count"]) != position_players:
            raise ValueError(f"Team {abbr} position_players_count mismatch")


def _assign_jerseys(team_players: List[Dict[str, Any]]) -> Dict[Any, int]:
    used = set()
    resolved: Dict[Any, int] = {}
    missing: List[Tuple[int, Any]] = []
    for raw in team_players:
        text = str(raw.get("jersey_number") or "").strip()
        if text.isdigit():
            used.add(int(text))
    for raw in sorted(team_players, key=lambda r: (int(r["mlb_id"]), str(r.get("name") or ""))):
        key = raw["mlb_id"]
        text = str(raw.get("jersey_number") or "").strip()
        if text.isdigit():
            resolved[key] = int(text)
        else:
            missing.append((int(raw["mlb_id"]), key))
    fallback = 60
    for mlb_id, key in sorted(missing):
        while fallback in used:
            fallback += 1
        resolved[key] = fallback
        used.add(fallback)
        fallback += 1
    return resolved


def build_roster_seed(
    snapshot_path: Path = DEFAULT_SNAPSHOT,
    curated_path: Path = DEFAULT_CURATED,
) -> Dict[str, Any]:
    with open(snapshot_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    _validate_snapshot(snapshot)

    with open(curated_path, "r", encoding="utf-8") as fh:
        curated_data = json.load(fh)
    curated_players = curated_data.get("players", []) if isinstance(curated_data, dict) else []
    curated_by_name = {_normalize_name(p.get("name")): p for p in curated_players}
    matched_curated = set()

    players_out: List[Dict[str, Any]] = []
    for abbr in TEAM_ORDER:
        team = snapshot["teams"][abbr]
        raw_players = list(team.get("all_players", []))
        jerseys = _assign_jerseys(raw_players)

        pitchers = [p for p in raw_players if p.get("is_pitcher")]
        batters = [p for p in raw_players if not p.get("is_pitcher")]

        def pitcher_sort_key(p: Dict[str, Any]) -> Tuple:
            stats = p.get("season_stats") or {}
            return (
                -_int_stat(stats.get("gamesStarted"), 0),
                -_int_stat(stats.get("gamesPitched", stats.get("gamesPlayed")), 0),
                -_int_stat(stats.get("numberOfPitches"), 0),
                int(p.get("mlb_id")),
                str(p.get("name") or ""),
            )

        pitchers_sorted = sorted(pitchers, key=pitcher_sort_key)
        starter_ids = {p["mlb_id"] for p in pitchers_sorted[:5]}

        def batter_sort_key(p: Dict[str, Any]) -> Tuple:
            stats = p.get("season_stats") or {}
            return (
                -_int_stat(stats.get("plateAppearances"), 0),
                -_int_stat(stats.get("gamesPlayed"), 0),
                -_int_stat(stats.get("atBats"), 0),
                str(p.get("name") or ""),
                int(p.get("mlb_id")),
            )

        batters_sorted = sorted(batters, key=batter_sort_key)

        ordered_team_players = batters_sorted + pitchers_sorted
        for raw in ordered_team_players:
            name = str(raw.get("name") or "").strip()
            key = _normalize_name(name)
            curated = curated_by_name.get(key)
            is_pitcher = bool(raw.get("is_pitcher"))
            throws = str(raw.get("throws") or "R").strip().upper()[:1] or "R"
            bats = str(raw.get("bats") or "R").strip().upper()[:1] or "R"
            jersey = jerseys[raw["mlb_id"]]
            vitals = _extract_vitals(raw, abbr, throws, bats)
            season_stats = _map_season_stats(raw.get("season_stats"), is_pitcher)
            raw_stats = raw.get("season_stats") if isinstance(raw.get("season_stats"), dict) else {}

            if is_pitcher:
                role = "starter" if raw["mlb_id"] in starter_ids else "bullpen"
                position = "SP" if role == "starter" else "RP"
            else:
                role = "batter"
                position = str(raw.get("position") or "DH").strip().upper() or "DH"
                if position in ("P", "SP", "RP", "CP"):
                    position = "DH"

            if curated is not None:
                matched_curated.add(key)
                record = {
                    "id": curated.get("id"),
                    "mlb_id": int(raw["mlb_id"]),
                    "name": name,
                    "team": abbr,
                    "position": position,
                    "role": role,
                    "jersey_number": jersey,
                    "throws": throws,
                    "bats": bats,
                    "vitals": vitals,
                }
                if is_pitcher:
                    record["motion_bio"] = copy.deepcopy(curated.get("motion_bio") or {})
                    record["ratings"] = copy.deepcopy(curated.get("ratings") or {})
                    record["arsenal"] = copy.deepcopy(curated.get("arsenal") or [])
                    record["season_stats"] = season_stats
                    record["live_game_stats"] = copy.deepcopy(curated.get("live_game_stats") or _zero_pitcher_live_stats())
                    record["traits"] = copy.deepcopy(curated.get("traits") or [])
                else:
                    record["ratings"] = copy.deepcopy(curated.get("ratings") or {})
                    record["traits"] = copy.deepcopy(curated.get("traits") or [])
                    record["hot_zones"] = copy.deepcopy(curated.get("hot_zones") or [])
                    record["season_stats"] = season_stats
                    record["live_game_stats"] = copy.deepcopy(curated.get("live_game_stats") or _zero_batter_live_stats())
            else:
                record = {
                    "id": int(raw["mlb_id"]),
                    "mlb_id": int(raw["mlb_id"]),
                    "name": name,
                    "team": abbr,
                    "position": position,
                    "role": role,
                    "jersey_number": jersey,
                    "throws": throws,
                    "bats": bats,
                    "vitals": vitals,
                }
                if is_pitcher:
                    arsenal, ratings, motion_bio = _derive_pitcher_profile(raw_stats, throws, role)
                    record["motion_bio"] = motion_bio
                    record["ratings"] = ratings
                    record["arsenal"] = arsenal
                    record["season_stats"] = season_stats
                    record["live_game_stats"] = _zero_pitcher_live_stats()
                    record["traits"] = []
                else:
                    record["ratings"] = _derive_batter_ratings(raw_stats, position)
                    record["traits"] = []
                    record["hot_zones"] = []
                    record["season_stats"] = season_stats
                    record["live_game_stats"] = _zero_batter_live_stats()
            players_out.append(record)

    # Ensure every player id is unique.
    ids = [p.get("id") for p in players_out]
    if len(ids) != len(set(ids)):
        duplicates = sorted({pid for pid in ids if ids.count(pid) > 1})
        raise ValueError(f"Duplicate player ids in generated seed: {duplicates}")

    snapshot_date = str(snapshot.get("fetched_at") or "").split("T")[0]
    seed = {
        "timestamp": snapshot.get("fetched_at"),
        "version": f"2026-40man-{snapshot_date}",
        "source": snapshot.get("source") or "https://statsapi.mlb.com",
        "source_snapshot_fetched_at": snapshot.get("fetched_at"),
        "roster_counts": {
            abbr: len([p for p in players_out if p["team"] == abbr]) for abbr in TEAM_ORDER
        },
        "curated_overrides": sorted(matched_curated),
        "players": players_out,
    }
    if isinstance(curated_data, dict):
        for key in ("pitchHistory", "atBatHistory"):
            if key in curated_data:
                seed[key] = copy.deepcopy(curated_data[key])
    return seed


def seed_checksum(path: Path = DEFAULT_OUT) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_seed(seed: Dict[str, Any], output_path: Path = DEFAULT_OUT) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(seed, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return output_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the full 2026 MLB roster seed.")
    parser.add_argument("--snapshot", default=str(DEFAULT_SNAPSHOT))
    parser.add_argument("--curated", default=str(DEFAULT_CURATED))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    seed = build_roster_seed(Path(args.snapshot), Path(args.curated))
    out = write_seed(seed, Path(args.out))
    counts = seed.get("roster_counts", {})
    print(f"Wrote {out}")
    print(
        f"Players: {len(seed['players'])} "
        f"(NYM={counts.get('NYM', 0)}, NYY={counts.get('NYY', 0)}); "
        f"curated overrides={len(seed.get('curated_overrides', []))}; "
        f"sha256={seed_checksum(out)[:12]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
