"""
Player profile construction from canonical Statcast data.

``build_profiles`` turns pitch-level features into the same player schema used
by ``backend/database/seed_data.json`` (ratings, arsenal, motion_bio, 13-zone
hot/cold slugging, season stats) plus provenance and sample-size metadata.
Low-sample players/fields are flagged as fallbacks rather than emitted as
overconfident ratings.
"""

import copy
import datetime
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .features import (
    LEAGUE_AVG_SLG,
    ZONE_NAMES,
    batter_zone_stats,
    circular_mean_deg,
    command_rating_from_spread_in,
    command_summary,
    is_pa_event_series,
    league_baselines,
    max_error_radius_for_command,
    pa_summary,
    pitch_metrics,
)
from .normalize import normalize_statcast
from .schema import PROFILE_SCHEMA_VERSION

DEFAULT_THRESHOLDS: Dict[str, Any] = {
    "min_pitch_type_pitches": 50,
    "min_pitcher_pitches": 50,
    "min_batter_pa": 50,
    "min_zone_bip": 20,
    "zone_shrink_k": 25,
    "platoon_min_pa": 25,
}

DEFAULT_ARM_SLOT_BY_Z = (
    (6.25, "OVER_TOP", 75.0),
    (5.75, "HIGH_THREE_QUARTERS", 62.0),
    (5.15, "THREE_QUARTERS", 46.0),
    (4.55, "LOW_THREE_QUARTERS", 32.0),
    (-1e9, "SIDEARM", 18.0),
)


# ─── Small helpers ───────────────────────────────────────────────────────────

def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _num(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return v


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _round(value: Any, digits: int = 2) -> float:
    return round(_num(value), digits)


def normalize_name(name: Any) -> str:
    text = str(name or "").strip().lower()
    return " ".join(text.split())


def _norm_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def _player_is_pitcher(target: Dict[str, Any], base: Optional[Dict[str, Any]]) -> bool:
    if base is not None:
        if base.get("position") in ("P", "SP", "RP", "CP") or base.get("arsenal"):
            return True
    if target.get("is_pitcher"):
        return True
    pos = str(target.get("position") or "").upper()
    if pos in ("P", "SP", "RP", "CP"):
        return True
    return bool(target.get("arsenal"))


def find_seed_match(
    seed_players: Optional[Sequence[Dict[str, Any]]], name: Any, mlb_id: Any = None
) -> Optional[Dict[str, Any]]:
    """Matches a profile/roster target to a curated seed record by MLBAM id or name."""
    if not seed_players:
        return None
    if mlb_id is not None:
        for player in seed_players:
            if player.get("mlb_id") == mlb_id or player.get("id") == mlb_id:
                return player
    wanted = normalize_name(name)
    if not wanted:
        return None
    for player in seed_players:
        if normalize_name(player.get("name")) == wanted:
            return player
    return None


# ─── Data loading helpers ────────────────────────────────────────────────────

def read_manifest(cache_dir: Optional[Path]) -> Dict[str, Any]:
    if cache_dir is None:
        return {}
    manifest_path = Path(cache_dir) / "manifest.json"
    if not manifest_path.exists():
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _read_table(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix in (".parquet", ".pq"):
        try:
            return pd.read_parquet(path)
        except ImportError as exc:  # pragma: no cover - depends on env
            raise RuntimeError(
                "Reading parquet cache requires pyarrow (pip install -r scripts/requirements-data.txt)"
            ) from exc
    if suffix in (".csv", ".txt"):
        return pd.read_csv(path)
    if suffix in (".json",):
        with open(path, "r", encoding="utf-8") as fh:
            return pd.DataFrame(json.load(fh))
    raise ValueError(f"Unsupported Statcast input file: {path}")


def load_raw_statcast(inputs: Optional[Sequence[Any]] = None, cache_dir: Optional[Any] = None) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Loads raw Statcast frames from explicit files/directories or a cache dir.

    Returns (raw_frame, provenance_metadata).
    """
    paths: List[Path] = []
    meta: Dict[str, Any] = {}
    for item in inputs or []:
        p = Path(item)
        if p.is_dir():
            for pattern in ("*.parquet", "*.csv"):
                paths.extend(sorted(p.rglob(pattern)))
            manifest = read_manifest(p)
            if manifest:
                meta.update(
                    {
                        "fetched_at": manifest.get("updated_at") or manifest.get("created_at"),
                        "manifest_schema_version": manifest.get("schema_version"),
                        "chunks": len(manifest.get("chunks", [])),
                    }
                )
        elif p.exists():
            paths.append(p)
        else:
            raise FileNotFoundError(f"Statcast input not found: {p}")

    if not paths and cache_dir:
        cache_path = Path(cache_dir)
        if cache_path.exists():
            for pattern in ("*.parquet", "*.csv"):
                paths.extend(sorted(cache_path.rglob(pattern)))
            manifest = read_manifest(cache_path)
            if manifest:
                meta.update(
                    {
                        "fetched_at": manifest.get("updated_at") or manifest.get("created_at"),
                        "manifest_schema_version": manifest.get("schema_version"),
                        "chunks": len(manifest.get("chunks", [])),
                    }
                )

    if not paths:
        return pd.DataFrame(), meta

    frames = [_read_table(path) for path in paths]
    combined = pd.concat(frames, ignore_index=True, sort=False)
    meta["input_files"] = [str(p) for p in paths]
    return combined, meta


# ─── Roster helpers ──────────────────────────────────────────────────────────

def roster_targets_from_data(roster_data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    targets: List[Dict[str, Any]] = []
    if not roster_data:
        return targets
    teams = roster_data.get("teams") if isinstance(roster_data, dict) else None
    if isinstance(teams, dict):
        for abbr in sorted(teams.keys()):
            team = teams[abbr] or {}
            for raw in team.get("all_players", []) or []:
                targets.append(_target_from_roster_player(raw, abbr))
    return targets


def _target_from_roster_player(raw: Dict[str, Any], team_abbr: Optional[str] = None) -> Dict[str, Any]:
    season_stats = raw.get("season_stats") or {}
    gs = _num(season_stats.get("gamesStarted") or season_stats.get("games_started"))
    is_pitcher = bool(raw.get("is_pitcher")) or str(raw.get("position", "")).upper() in ("P", "SP", "RP", "CP")
    team = raw.get("team") or team_abbr or "NYY"
    pos = str(raw.get("position") or ("P" if is_pitcher else "DH")).upper()
    role = "batter"
    if is_pitcher:
        is_starter = gs > 5 or pos in ("SP", "P") and gs >= 1
        role = "starter" if is_starter else "pitcher"
        if pos in ("P", "SP", "RP", "CP"):
            pos = "SP" if is_starter else "RP"
        else:
            pos = "SP" if is_starter else "RP"
    jersey_raw = raw.get("jersey_number", raw.get("number", 99))
    jersey_num = _int(jersey_raw, 99) if str(jersey_raw).strip().isdigit() else 99
    return {
        "mlb_id": raw.get("mlb_id"),
        "name": str(raw.get("name") or "").strip(),
        "team": team,
        "position": pos,
        "role": role,
        "is_pitcher": is_pitcher,
        "jersey_number": jersey_num,
        "throws": str(raw.get("throws") or "R").upper()[:1] or "R",
        "bats": str(raw.get("bats") or "R").upper()[:1] or "R",
        "season_stats": season_stats,
        "roster_raw": raw,
    }


def _targets_from_canonical(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Fallback target discovery when no roster metadata is supplied."""
    targets: List[Dict[str, Any]] = []
    if df is None or len(df) == 0:
        return targets
    pitcher_info = {}
    for pid, group in df.dropna(subset=["pitcher"]).groupby("pitcher"):
        first = group.iloc[0]
        pitcher_info[int(pid)] = {
            "name": str(first.get("player_name") or f"Pitcher {int(pid)}"),
            "team": str(first.get("home_team") or first.get("away_team") or "NYY"),
            "throws": str(first.get("p_throws") or "R"),
        }
    for pid, info in sorted(pitcher_info.items()):
        targets.append(
            {
                "mlb_id": int(pid),
                "name": info["name"],
                "team": info["team"],
                "position": "SP",
                "role": "starter",
                "is_pitcher": True,
                "jersey_number": 99,
                "throws": info["throws"],
                "bats": "R",
                "season_stats": {},
            }
        )
    batter_info = {}
    for bid, group in df.dropna(subset=["batter"]).groupby("batter"):
        first = group.iloc[0]
        batter_info[int(bid)] = {
            "name": str(first.get("player_name") or f"Batter {int(bid)}"),
            "team": str(first.get("home_team") or first.get("away_team") or "NYY"),
            "bats": str(first.get("stand") or "R"),
            "throws": "R",
        }
    for bid, info in sorted(batter_info.items()):
        targets.append(
            {
                "mlb_id": int(bid),
                "name": info["name"],
                "team": info["team"],
                "position": "DH",
                "role": "batter",
                "is_pitcher": False,
                "jersey_number": 99,
                "throws": info["throws"],
                "bats": info["bats"],
                "season_stats": {},
            }
        )
    return targets


# ─── Stat helpers ────────────────────────────────────────────────────────────

def _season_stats_mapping(roster_stats: Dict[str, Any]) -> Dict[str, Any]:
    """Normalizes common StatsAPI camelCase season stats into seed snake_case keys."""
    rs = roster_stats or {}
    mapping = {
        "gamesPlayed": "games",
        "games": "games",
        "gamesStarted": "games_started",
        "games_started": "games_started",
        "inningsPitched": "innings_pitched",
        "earnedRuns": "earned_runs",
        "wins": "wins",
        "losses": "losses",
        "saves": "saves",
        "era": "era",
        "whip": "whip",
        "rbi": "rbis",
        "runs": "runs",
        "stolenBases": "stolen_bases",
        "caughtStealing": "caught_stealing",
    }
    out: Dict[str, Any] = {}
    for src, dst in mapping.items():
        if src in rs and rs[src] is not None:
            val = rs[src]
            if isinstance(val, str):
                try:
                    val = float(val)
                except ValueError:
                    pass
            out[dst] = val
    return out


def _build_batter_season_stats(
    pitches: pd.DataFrame, roster_stats: Dict[str, Any]
) -> Dict[str, Any]:
    pa = pa_summary(pitches)
    out = _season_stats_mapping(roster_stats)
    games = 0
    if len(pitches) and "game_pk" in pitches.columns:
        games = int(pitches["game_pk"].dropna().nunique())
    if games:
        out["games"] = games
    out.update(
        {
            "at_bats": pa["ab"],
            "hits": pa["hits"],
            "doubles": pa["doubles"],
            "triples": pa["triples"],
            "home_runs": pa["hr"],
            "walks": pa["bb"],
            "strikeouts": pa["k"],
            "avg": pa["avg"],
            "obp": pa["obp"],
            "slg": pa["slg"],
            "ops": pa["ops"],
            "babip": pa["babip"],
            "plate_appearances": pa["pa"],
        }
    )
    out.setdefault("rbis", 0)
    out.setdefault("runs", 0)
    return out


def _build_pitcher_season_stats(
    pitches: pd.DataFrame, roster_stats: Dict[str, Any]
) -> Dict[str, Any]:
    pa = pa_summary(pitches)
    out = _season_stats_mapping(roster_stats)
    if pa["pa"] > 0:
        out.update(
            {
                "batters_faced": pa["pa"],
                "strikeouts": pa["k"],
                "walks_allowed": pa["bb"],
                "hits_allowed": pa["hits"],
                "home_runs_allowed": pa["hr"],
            }
        )
    return out


def _arm_slot_for_release_z(release_z: float) -> Tuple[str, float]:
    for threshold, slot, angle in DEFAULT_ARM_SLOT_BY_Z:
        if release_z >= threshold:
            return slot, angle
    return "THREE_QUARTERS", 46.0


def _release_point_and_consistency(
    pitches: pd.DataFrame, throws: str
) -> Tuple[Dict[str, Any], float, List[str]]:
    fallback_fields: List[str] = []
    x = pd.to_numeric(pitches.get("release_pos_x"), errors="coerce") if len(pitches) else pd.Series(dtype=float)
    y = pd.to_numeric(pitches.get("release_pos_y"), errors="coerce") if len(pitches) else pd.Series(dtype=float)
    z = pd.to_numeric(pitches.get("release_pos_z"), errors="coerce") if len(pitches) else pd.Series(dtype=float)
    hand = "L" if str(throws).upper().startswith("L") else "R"
    default = {
        "x": 1.85 if hand == "L" else -1.85,
        "y": 54.5,
        "z": 5.9,
    }
    release = {}
    for name, series in (("x", x), ("y", y), ("z", z)):
        clean = series.dropna() if len(series) else series
        if len(clean) >= 1:
            release[name] = round(float(clean.mean()), 2)
        else:
            release[name] = default[name]
            fallback_fields.append(f"motion_bio.release_point_ft.{name}")
    slot, slot_angle = _arm_slot_for_release_z(release["z"])
    if len(x.dropna()) > 1 and len(z.dropna()) > 1:
        spread = math.sqrt(float(np.var(x.dropna(), ddof=1)) + float(np.var(z.dropna(), ddof=1)))
        consistency = _clamp(round(95.0 - spread * 35.0, 1), 55.0, 95.0)
    else:
        consistency = 80.0
        fallback_fields.append("consistency")
    motion_bio = {
        "arm_slot": slot,
        "arm_slot_angle_deg": slot_angle,
        "release_point_ft": release,
    }
    return motion_bio, consistency, fallback_fields


def _movement_rating(hb: float, ivb: float, league_pt: Dict[str, Any]) -> float:
    league_mag = abs(_num(league_pt.get("horizontal_break_in"))) + abs(
        _num(league_pt.get("induced_vertical_break_in"))
    )
    if league_mag <= 0:
        league_mag = 18.0
    mag = abs(_num(hb)) + abs(_num(ivb))
    return _clamp(round(70.0 + (mag - league_mag) * 1.1, 1), 40.0, 99.0)


def _stuff_plus_proxy(
    velocity: float, hb: float, ivb: float, whiff_pct: float, league_pt: Dict[str, Any]
) -> int:
    league_velo = _num(league_pt.get("velocity", {}).get("mean"), 93.0)
    league_break = abs(_num(league_pt.get("horizontal_break_in"))) + abs(
        _num(league_pt.get("induced_vertical_break_in"))
    )
    if league_break <= 0:
        league_break = 18.0
    league_whiff = _num(league_pt.get("whiff_pct"), 25.0)
    move_mag = abs(_num(hb)) + abs(_num(ivb))
    score = (
        100.0
        + (velocity - league_velo) * 1.25
        + (move_mag - league_break) * 0.8
        + (whiff_pct - league_whiff) * 0.45
    )
    return int(round(_clamp(score, 60.0, 160.0)))


def _run_value_proxy(
    group: pd.DataFrame,
    whiff_pct: float,
    chase_pct: float,
    zone_pct: float,
    gb_pct: float,
    league_pt: Dict[str, Any],
) -> Tuple[float, str]:
    delta = pd.to_numeric(group.get("delta_run_exp"), errors="coerce") if len(group) else pd.Series(dtype=float)
    clean = delta.dropna() if len(delta) else delta
    if len(clean) >= 5:
        return round(float(clean.mean()) * 100.0, 2), "delta_run_exp"
    proxy = (
        (whiff_pct - _num(league_pt.get("whiff_pct"), 25.0)) * 0.15
        + (chase_pct - _num(league_pt.get("chase_pct"), 28.0)) * 0.05
        + (zone_pct - _num(league_pt.get("zone_pct"), 50.0)) * 0.03
        - (gb_pct - _num(league_pt.get("gb_pct"), 42.0)) * 0.02
    )
    return round(proxy, 2), "rate_proxy"


def _tunnel_partners(arsenal: List[Dict[str, Any]]) -> None:
    for entry in arsenal:
        others = [other for other in arsenal if other is not entry and other.get("id")]
        if not others:
            entry["tunnel_partners"] = []
            continue

        def distance(other: Dict[str, Any]) -> Tuple[float, str]:
            velo_gap = abs(_num(entry.get("velocity_mph")) - _num(other.get("velocity_mph"))) / 8.0
            hb_gap = abs(_num(entry.get("horizontal_break_in")) - _num(other.get("horizontal_break_in"))) / 10.0
            ivb_gap = abs(
                _num(entry.get("induced_vertical_break_in")) - _num(other.get("induced_vertical_break_in"))
            ) / 10.0
            return (round(velo_gap + hb_gap + ivb_gap, 4), str(other.get("id")))

        others_sorted = sorted(others, key=distance)
        entry["tunnel_partners"] = [str(o["id"]) for o in others_sorted[:2]]


# ─── Fallback records ────────────────────────────────────────────────────────

def _fallback_profile(
    target: Dict[str, Any],
    base: Optional[Dict[str, Any]],
    *,
    reason: str,
    sample_size: Dict[str, Any],
    confidence: float,
    is_pitcher: bool,
) -> Dict[str, Any]:
    if base is not None:
        record = copy.deepcopy(base)
    else:
        record = {
            "name": target.get("name") or "Unknown Player",
            "team": target.get("team") or "NYY",
            "position": target.get("position") or ("P" if is_pitcher else "DH"),
            "role": target.get("role") or ("pitcher" if is_pitcher else "batter"),
            "jersey_number": target.get("jersey_number") or 99,
            "throws": target.get("throws") or "R",
            "bats": target.get("bats") or "R",
            "ratings": (
                {
                    "velocity_rating": 70.0,
                    "break_rating": 70.0,
                    "arm_strength": 70.0,
                    "control": 72.0,
                    "stamina": 78.0,
                    "composure": 72.0,
                    "consistency": 78.0,
                }
                if is_pitcher
                else {"power": 60.0, "contact": 60.0, "vision": 60.0, "speed": 55.0, "fielding": 60.0}
            ),
            "season_stats": {},
            "live_game_stats": {},
            "traits": [],
        }
        if is_pitcher:
            record["motion_bio"] = {
                "arm_slot": "THREE_QUARTERS",
                "arm_slot_angle_deg": 45.0,
                "release_point_ft": {
                    "x": 1.85 if str(record.get("throws")).upper().startswith("L") else -1.85,
                    "y": 54.5,
                    "z": 5.9,
                },
            }
            record["arsenal"] = []
        else:
            record["hot_zones"] = batter_zone_stats(pd.DataFrame(), bats=record["bats"])

    record["id"] = base.get("id") if base is not None else target.get("id") or target.get("mlb_id")
    record["mlb_id"] = target.get("mlb_id")
    record["source"] = "fallback"
    record["confidence"] = round(_clamp(confidence, 0.0, 1.0), 3)
    record["sample_size"] = sample_size
    record["fallback_fields"] = ["profile"]
    record["fallback_reasons"] = [reason]
    if base is None:
        record.setdefault("live_game_stats", {})
    return record


# ─── Pitcher profile ─────────────────────────────────────────────────────────

def build_pitcher_profile(
    target: Dict[str, Any],
    canonical: pd.DataFrame,
    league: Dict[str, Any],
    thresholds: Dict[str, Any],
    base: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    mlb_id = target.get("mlb_id")
    pitches = (
        canonical[canonical["pitcher"] == mlb_id]
        if mlb_id is not None and len(canonical)
        else canonical.iloc[0:0]
    )
    total_pitches = int(len(pitches))
    min_type = int(thresholds["min_pitch_type_pitches"])
    min_pitcher = int(thresholds["min_pitcher_pitches"])
    sample_size = {"pitches": total_pitches, "pitch_types": {}}

    if total_pitches < min_pitcher or total_pitches == 0:
        return _fallback_profile(
            target,
            base,
            reason="insufficient_pitch_sample",
            sample_size=sample_size,
            confidence=total_pitches / float(max(1, min_pitcher)),
            is_pitcher=True,
        )

    groups: List[Tuple[str, pd.DataFrame]] = []
    excluded: List[Dict[str, Any]] = []
    for pitch_id, group in pitches.groupby("pitch_id", dropna=True, sort=True):
        pid = str(pitch_id)
        n = int(len(group))
        sample_size["pitch_types"][pid] = n
        if n >= min_type:
            groups.append((pid, group))
        else:
            first = group.iloc[0]
            excluded.append(
                {
                    "pitch_id": pid,
                    "pitch_code": str(first.get("pitch_type")),
                    "sample_size": n,
                    "reason": "below_pitch_type_threshold",
                }
            )

    if not groups:
        return _fallback_profile(
            target,
            base,
            reason="no_pitch_type_meets_threshold",
            sample_size=sample_size,
            confidence=total_pitches / float(max(1, min_type)),
            is_pitcher=True,
        )

    league_types = league.get("pitch_types", {})
    total_qualified = sum(len(g) for _, g in groups)
    arsenal: List[Dict[str, Any]] = []
    fallback_fields: List[str] = []
    run_value_bases: List[str] = []
    control_values: List[float] = []
    control_weights: List[int] = []

    for pid, group in groups:
        first = group.iloc[0]
        code = str(first.get("pitch_type") or "")
        league_pt = league_types.get(code, {})
        velocity = pd.to_numeric(group.get("release_speed"), errors="coerce")
        vclean = velocity.dropna()
        vmean = float(vclean.mean()) if len(vclean) else 0.0
        vmin = float(vclean.min()) if len(vclean) else vmean
        vmax = float(vclean.max()) if len(vclean) else vmean
        spin = pd.to_numeric(group.get("release_spin_rate"), errors="coerce")
        spin_clean = spin.dropna()
        if len(spin_clean):
            spin_mean = int(round(float(spin_clean.mean())))
        else:
            spin_mean = int(round(_num(league_pt.get("spin_rate", {}).get("mean"), 2400.0)))
            fallback_fields.append(f"arsenal.{pid}.spin_rate_rpm")
        spin_axis = circular_mean_deg(group.get("spin_axis", []))
        if spin_axis == 0.0 and not _has_non_null(group.get("spin_axis")):
            spin_axis = _num(league_pt.get("spin_axis_deg"), 180.0)
        hb_series = pd.to_numeric(group.get("horizontal_break_in"), errors="coerce").dropna()
        ivb_series = pd.to_numeric(group.get("induced_vertical_break_in"), errors="coerce").dropna()
        if len(hb_series):
            hb = round(float(hb_series.mean()), 2)
        else:
            hb = _num(league_pt.get("horizontal_break_in"))
            fallback_fields.append(f"arsenal.{pid}.horizontal_break_in")
        if len(ivb_series):
            ivb = round(float(ivb_series.mean()), 2)
        else:
            ivb = _num(league_pt.get("induced_vertical_break_in"))
            fallback_fields.append(f"arsenal.{pid}.induced_vertical_break_in")

        cmd = command_summary(group)
        if cmd["samples"] > 0:
            command = command_rating_from_spread_in(cmd["spread_in"])
        else:
            command = _num(league.get("command", {}).get("spread_in"), 6.0)
            command = command_rating_from_spread_in(command) if command else 75.0
        max_radius = max_error_radius_for_command(command)
        sigma = round((max_radius / 12.0) / 2.5, 4)
        metrics = pitch_metrics(group)
        stuff_plus = _stuff_plus_proxy(vmean, hb, ivb, metrics["whiff_pct"], league_pt)
        run_value, rv_basis = _run_value_proxy(
            group,
            metrics["whiff_pct"],
            metrics["chase_pct"],
            metrics["zone_pct"],
            metrics["gb_pct"],
            league_pt,
        )
        run_value_bases.append(rv_basis)
        break_rating = _movement_rating(hb, ivb, league_pt)
        entry = {
            "id": pid,
            "pitch": str(first.get("pitch_name") or pid),
            "name": str(first.get("pitch_name") or pid),
            "category": str(first.get("pitch_category") or "FASTBALL"),
            "savant_code": code,
            "savant_codes": sorted(
                {str(c) for c in group.get("pitch_type", pd.Series(dtype=object)).dropna().unique()}
            ),
            "velocity_mph": round(vmean, 1),
            "velocity_min_mph": round(vmin, 1),
            "velocity_max_mph": round(vmax, 1),
            "velocity_display": f"{round(vmin)}–{round(vmax)} mph",
            "command": round(float(command), 1),
            "control_rating": round(float(command), 1),
            "break_rating": round(float(break_rating), 1),
            "max_radius_inches": max_radius,
            "sigma": sigma,
            "spin_rpm": spin_mean,
            "spin_rate_rpm": spin_mean,
            "spin_axis_deg": spin_axis,
            "horizontal_break_in": hb,
            "induced_vertical_break_in": ivb,
            "usage_pct": round(len(group) / float(total_qualified), 4),
            "run_value_basis": rv_basis,
            "statcast": {
                "whiff_pct": metrics["whiff_pct"],
                "chase_pct": metrics["chase_pct"],
                "gb_pct": metrics["gb_pct"],
                "stuff_plus": stuff_plus,
                "zone_pct": metrics["zone_pct"],
                "run_value": run_value,
            },
            "sample_size": int(len(group)),
            "confidence": round(min(1.0, len(group) / float(max(1, min_type))), 3),
            "source": "statcast",
        }
        arsenal.append(entry)
        control_values.append(float(command))
        control_weights.append(int(len(group)))

    _tunnel_partners(arsenal)
    arsenal.sort(key=lambda item: (-item.get("usage_pct", 0.0), str(item.get("id"))))

    throws = target.get("throws") or (base or {}).get("throws") or "R"
    motion_bio, release_consistency, release_fallbacks = _release_point_and_consistency(
        pitches, throws
    )
    fallback_fields.extend(release_fallbacks)

    weighted_cmd = (
        sum(v * w for v, w in zip(control_values, control_weights))
        / float(sum(control_weights))
        if control_weights
        else 75.0
    )
    top_velocity = max(_num(item["velocity_max_mph"]) for item in arsenal)
    velocity_rating = _clamp(round(55.0 + (top_velocity - 80.0) * 2.2, 1), 30.0, 99.0)
    break_rating = round(
        sum(item["break_rating"] * item["sample_size"] for item in arsenal)
        / float(sum(item["sample_size"] for item in arsenal)),
        1,
    )
    arm_strength = _clamp(round(velocity_rating + 2.0, 1), 30.0, 99.0)
    stats = target.get("season_stats") or {}
    gs = _num(stats.get("gamesStarted") or stats.get("games_started"))
    position = target.get("position") or (base or {}).get("position") or "P"
    role = target.get("role") or (base or {}).get("role") or "pitcher"
    is_starter = position in ("SP", "P") or role in ("starter", "SP") or gs > 5
    stamina = _clamp(round((86.0 if is_starter else 68.0) + min(8.0, gs * 0.4), 1), 55.0, 95.0)
    composure = _clamp(round(65.0 + (weighted_cmd - 75.0) * 0.4, 1), 50.0, 95.0)

    ratings = {
        "velocity_rating": velocity_rating,
        "break_rating": break_rating,
        "arm_strength": arm_strength,
        "control": round(weighted_cmd, 1),
        "stamina": stamina,
        "composure": composure,
        "consistency": release_consistency,
    }

    season_stats = _build_pitcher_season_stats(pitches, stats)
    team = target.get("team") or (base or {}).get("team") or "NYY"
    jersey = target.get("jersey_number")
    if jersey is None and base is not None:
        jersey = base.get("jersey_number")
    profile = {
        "id": base.get("id") if base is not None else (target.get("id") or mlb_id),
        "mlb_id": mlb_id,
        "name": target.get("name") or (base or {}).get("name") or "Unknown Player",
        "team": team,
        "position": position,
        "role": role,
        "jersey_number": _int(jersey, 99),
        "throws": throws,
        "bats": target.get("bats") or (base or {}).get("bats") or "R",
        "motion_bio": motion_bio,
        "ratings": ratings,
        "arsenal": arsenal,
        "season_stats": season_stats,
        "live_game_stats": copy.deepcopy((base or {}).get("live_game_stats") or {}),
        "traits": copy.deepcopy((base or {}).get("traits") or []),
        "source": "statcast",
        "confidence": round(min(item["confidence"] for item in arsenal), 3),
        "sample_size": sample_size,
        "fallback_fields": sorted(set(fallback_fields)),
        "fallback_reasons": [],
        "excluded_pitch_types": excluded,
        "run_value_basis": (
            "delta_run_exp"
            if run_value_bases and all(b == "delta_run_exp" for b in run_value_bases)
            else "rate_proxy"
        ),
    }
    return profile


def _has_non_null(series: Any) -> bool:
    if series is None:
        return False
    try:
        return bool(pd.Series(series).notna().any())
    except Exception:
        return False


# ─── Batter profile ──────────────────────────────────────────────────────────

def build_batter_profile(
    target: Dict[str, Any],
    canonical: pd.DataFrame,
    league: Dict[str, Any],
    thresholds: Dict[str, Any],
    base: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    mlb_id = target.get("mlb_id")
    pitches = (
        canonical[canonical["batter"] == mlb_id]
        if mlb_id is not None and len(canonical)
        else canonical.iloc[0:0]
    )
    pa = pa_summary(pitches)
    metrics = pitch_metrics(pitches)
    min_pa = int(thresholds["min_batter_pa"])
    sample_size = {"pitches": int(len(pitches)), "pa": pa["pa"], "bip": metrics["bip_count"]}

    if pa["pa"] < min_pa or pa["pa"] == 0:
        return _fallback_profile(
            target,
            base,
            reason="insufficient_pa_sample",
            sample_size=sample_size,
            confidence=pa["pa"] / float(max(1, min_pa)),
            is_pitcher=False,
        )

    league_pa = league.get("pa", {})
    league_pitch = league.get("pitch", {})
    league_bb = league.get("batted_ball", {})

    contact = _clamp(
        round(
            60.0
            + (_num(league_pa.get("k_pct"), 22.0) - pa["k_pct"]) * 1.8
            + (_num(league_pitch.get("whiff_pct"), 25.0) - metrics["whiff_pct"]) * 0.7,
            1,
        ),
        25.0,
        99.0,
    )
    power = _clamp(
        round(
            55.0
            + (metrics["ev_p90"] - _num(league_bb.get("ev", {}).get("p90"), 102.0)) * 1.0
            + (pa["hr_pct"] - _num(league_pa.get("hr_pct"), 3.0)) * 3.5
            + (pa["slg"] - _num(league_pa.get("slg"), 0.400)) * 25.0,
            1,
        ),
        25.0,
        99.0,
    )
    vision = _clamp(
        round(
            60.0
            + (pa["bb_pct"] - _num(league_pa.get("bb_pct"), 8.5)) * 3.0
            - (pa["k_pct"] - _num(league_pa.get("k_pct"), 22.0)) * 1.2,
            1,
        ),
        25.0,
        99.0,
    )

    fallback_fields: List[str] = ["fielding"]
    stats = target.get("season_stats") or {}
    sb = _num(stats.get("stolenBases") or stats.get("stolen_bases"))
    games = _num(stats.get("gamesPlayed") or stats.get("games"))
    if games > 0:
        sb_rate = sb / games * 162.0
        speed = _clamp(round(55.0 + (sb_rate - 10.0) * 1.2, 1), 30.0, 99.0)
    else:
        speed = _num((base or {}).get("ratings", {}).get("speed"), 60.0)
        fallback_fields.append("speed")
    fielding = _num((base or {}).get("ratings", {}).get("fielding"), 65.0)

    ratings = {
        "power": power,
        "contact": contact,
        "vision": vision,
        "speed": speed,
        "fielding": fielding,
    }

    bats = target.get("bats") or (base or {}).get("bats") or "R"
    hot_zones = batter_zone_stats(
        pitches,
        bats=bats,
        min_zone_bip=int(thresholds["min_zone_bip"]),
        shrink_k=int(thresholds["zone_shrink_k"]),
    )
    statcast_zones = sum(1 for z in hot_zones if z["source"] == "statcast")
    if statcast_zones == 0:
        fallback_fields.append("hot_zones")
    elif statcast_zones < len(ZONE_NAMES):
        fallback_fields.append("hot_zones_partial")

    platoon_min = int(thresholds.get("platoon_min_pa", 25))
    platoon: Dict[str, Any] = {}
    for hand in ("L", "R"):
        subset = pitches[pitches["p_throws"] == hand] if len(pitches) else pitches
        sub_pa = pa_summary(subset)
        sub_metrics = pitch_metrics(subset)
        platoon[f"vs_{hand}"] = {
            "pa": sub_pa["pa"],
            "k_pct": sub_pa["k_pct"],
            "bb_pct": sub_pa["bb_pct"],
            "hr_pct": sub_pa["hr_pct"],
            "babip": sub_pa["babip"],
            "slg": sub_pa["slg"],
            "whiff_pct": sub_metrics["whiff_pct"],
            "source": "statcast" if sub_pa["pa"] >= platoon_min else "fallback",
        }

    season_stats = _build_batter_season_stats(pitches, stats)
    team = target.get("team") or (base or {}).get("team") or "NYY"
    jersey = target.get("jersey_number")
    if jersey is None and base is not None:
        jersey = base.get("jersey_number")
    return {
        "id": base.get("id") if base is not None else (target.get("id") or mlb_id),
        "mlb_id": mlb_id,
        "name": target.get("name") or (base or {}).get("name") or "Unknown Player",
        "team": team,
        "position": target.get("position") or (base or {}).get("position") or "DH",
        "role": target.get("role") or (base or {}).get("role") or "batter",
        "jersey_number": _int(jersey, 99),
        "throws": target.get("throws") or (base or {}).get("throws") or "R",
        "bats": bats,
        "ratings": ratings,
        "hot_zones": hot_zones,
        "traits": copy.deepcopy((base or {}).get("traits") or []),
        "season_stats": season_stats,
        "live_game_stats": copy.deepcopy((base or {}).get("live_game_stats") or {}),
        "platoon_splits": platoon,
        "source": "statcast",
        "confidence": round(min(1.0, pa["pa"] / float(max(1, min_pa))), 3),
        "sample_size": sample_size,
        "fallback_fields": sorted(set(fallback_fields)),
        "fallback_reasons": [],
    }


# ─── Profile builder entrypoint ──────────────────────────────────────────────

def build_profiles(
    raw_frame: Any,
    *,
    roster_data: Optional[Dict[str, Any]] = None,
    seed_players: Optional[Sequence[Dict[str, Any]]] = None,
    thresholds: Optional[Dict[str, Any]] = None,
    generated_at: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    query: Optional[Dict[str, Any]] = None,
    provenance: Optional[Dict[str, Any]] = None,
    normalize: bool = True,
) -> Dict[str, Any]:
    """Builds the full statcast_profiles artifact from raw or canonical rows."""
    merged_thresholds = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        merged_thresholds.update({k: v for k, v in thresholds.items() if v is not None})

    if normalize and isinstance(raw_frame, pd.DataFrame) and "pitch_id" not in raw_frame.columns:
        canonical = normalize_statcast(raw_frame)
    elif raw_frame is None or len(raw_frame) == 0:
        canonical = pd.DataFrame()
    else:
        canonical = raw_frame

    league = league_baselines(canonical) if len(canonical) else league_baselines(pd.DataFrame())

    targets = roster_targets_from_data(roster_data)
    if not targets:
        targets = _targets_from_canonical(canonical)
    if not targets and seed_players:
        for p in seed_players:
            targets.append(
                {
                    "mlb_id": p.get("mlb_id"),
                    "name": p.get("name"),
                    "team": p.get("team"),
                    "position": p.get("position"),
                    "role": p.get("role"),
                    "is_pitcher": p.get("role") in ("pitcher", "starter") or bool(p.get("arsenal")),
                    "jersey_number": p.get("jersey_number"),
                    "throws": p.get("throws"),
                    "bats": p.get("bats"),
                    "season_stats": p.get("season_stats") or {},
                }
            )

    profiles: List[Dict[str, Any]] = []
    for target in targets:
        base = find_seed_match(seed_players, target.get("name"), target.get("mlb_id"))
        if base is not None:
            if target.get("team") is None:
                target["team"] = base.get("team")
            if target.get("throws") is None:
                target["throws"] = base.get("throws")
            if target.get("bats") is None:
                target["bats"] = base.get("bats")
            if target.get("jersey_number") is None:
                target["jersey_number"] = base.get("jersey_number")
            if not target.get("season_stats"):
                target["season_stats"] = base.get("season_stats") or {}
        is_pitcher = _player_is_pitcher(target, base)
        if is_pitcher:
            profile = build_pitcher_profile(target, canonical, league, merged_thresholds, base)
        else:
            profile = build_batter_profile(target, canonical, league, merged_thresholds, base)
        profiles.append(profile)

    profiles.sort(key=lambda p: (normalize_name(p.get("name")), str(p.get("mlb_id") or "")))

    dates = None
    if start_date or end_date:
        dates = {"start": start_date, "end": end_date}
    elif len(canonical) and "game_date" in canonical.columns:
        clean_dates = canonical["game_date"].dropna()
        if len(clean_dates):
            dates = {"start": str(clean_dates.min()), "end": str(clean_dates.max())}

    artifact = {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "source": "baseball_savant_statcast",
        "generated_at": generated_at
        or datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "fetched_at": (provenance or {}).get("fetched_at"),
        "date_range": dates or {"start": None, "end": None},
        "row_count": int(len(canonical)),
        "pa_count": league.get("pa", {}).get("pa", 0),
        "query": query or {},
        "thresholds": merged_thresholds,
        "league_baselines": league,
        "profiles_meta": {
            "total_players": len(profiles),
            "statcast_players": sum(1 for p in profiles if p.get("source") == "statcast"),
            "fallback_players": sum(1 for p in profiles if p.get("source") == "fallback"),
            "run_value_basis": "delta_run_exp_when_available_else_rate_proxy",
            "command_residual_proxy": "within-zone plate location residual relative to fixed Savant zone centers",
        },
        "players": profiles,
    }
    if provenance:
        artifact.update({k: v for k, v in provenance.items() if k not in artifact})
    return artifact


def write_profiles_artifact(artifact: Dict[str, Any], output_path: Any) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return path


def artifact_checksum(artifact: Dict[str, Any]) -> str:
    """Deterministic sha256 over the canonical JSON serialization."""
    import hashlib

    payload = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
