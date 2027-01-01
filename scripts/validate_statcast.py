#!/usr/bin/env python3
"""
Validate generated Statcast player profiles against simulated gameplay.

Compares empirical league baselines (from statcast_profiles.json) with
deterministic seeded GameEngine runs (~2,000 PA by default), writes
backend/database/statcast_calibration.json, and flags out-of-band deltas or
below-threshold/fallback players.
"""

import argparse
import datetime
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
for path in (str(ROOT_DIR), str(SCRIPT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from statcast.schema import CALIBRATION_SCHEMA_VERSION, PROFILE_SCHEMA_VERSION  # noqa: E402

DEFAULT_PROFILES = ROOT_DIR / "backend" / "database" / "statcast_profiles.json"
DEFAULT_SEED = ROOT_DIR / "backend" / "database" / "seed_data.json"
DEFAULT_OUT = ROOT_DIR / "backend" / "database" / "statcast_calibration.json"

DEFAULT_TOLERANCES: Dict[str, float] = {
    "k_pct": 5.0,
    "bb_pct": 4.0,
    "hr_pct": 3.5,
    "babip": 0.050,
    "whiff_pct": 8.0,
    "chase_pct": 10.0,
    "zone_pct": 10.0,
    "gb_pct": 12.0,
    "ev_mean": 8.0,
    "la_mean": 8.0,
    "spray_mean": 15.0,
    "command_radial_in": 6.0,
}

TEAM_NAMES = {
    "NYY": "New York Yankees",
    "NYM": "New York Mets",
    "New York Yankees": "New York Yankees",
    "New York Mets": "New York Mets",
}


def _num(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return v


def _pct(num: float, den: float) -> float:
    if den <= 0:
        return 0.0
    return round(100.0 * num / den, 2)


def _round(value: Any, digits: int = 3) -> float:
    return round(_num(value), digits)


def _load_json(path: Any) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ─── Roster construction ─────────────────────────────────────────────────────

def build_team_rosters(players: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Builds two GameEngine-compatible team roster dicts from player records."""
    from backend.engine.models.player import Player

    teams: Dict[str, Dict[str, Any]] = {}
    for record in players or []:
        if not isinstance(record, dict):
            continue
        team_key = str(record.get("team") or "NYY").strip()
        team_name = TEAM_NAMES.get(team_key.upper(), TEAM_NAMES.get(team_key, team_key))
        bucket = teams.setdefault(
            team_name,
            {"team_name": team_name, "batters": [], "pitchers": []},
        )
        try:
            player = Player.from_dict(record)
        except Exception:
            continue
        if player.is_pitcher:
            bucket["pitchers"].append(player)
        else:
            bucket["batters"].append(player)

    if not teams:
        raise ValueError("No players available to build simulation rosters")

    # Guarantee two sides for GameEngine even with a tiny fixture.
    team_list = [teams[name] for name in sorted(teams.keys())]
    if len(team_list) == 1:
        only = team_list[0]
        team_list.append(
            {
                "team_name": only["team_name"] + " Opponent",
                "batters": list(only["batters"]),
                "pitchers": list(only["pitchers"]),
            }
        )

    fallback_batter = Player.from_dict(
        {
            "id": 999001,
            "name": "Calibration Batter",
            "position": "DH",
            "bats": "R",
            "throws": "R",
            "ratings": {"contact": 70, "power": 70, "vision": 70, "speed": 60, "fielding": 60},
        }
    )
    fallback_pitcher = Player.from_dict(
        {
            "id": 999002,
            "name": "Calibration Pitcher",
            "position": "SP",
            "role": "starter",
            "throws": "R",
            "bats": "R",
            "ratings": {
                "velocity_rating": 75,
                "break_rating": 75,
                "arm_strength": 75,
                "control": 75,
                "stamina": 80,
                "composure": 75,
                "consistency": 80,
            },
            "arsenal": [
                {
                    "id": "4SFB",
                    "name": "4-Seam Fastball",
                    "category": "FASTBALL",
                    "velocity_mph": 94.0,
                    "spin_rate_rpm": 2300,
                    "command": 75.0,
                    "break_rating": 78.0,
                    "horizontal_break_in": -7.0,
                    "induced_vertical_break_in": 15.0,
                }
            ],
        }
    )

    rosters: Dict[str, Dict[str, Any]] = {}
    for bucket in team_list[:2]:
        name = bucket["team_name"]
        batters = list(bucket["batters"]) or [fallback_batter]
        pitchers = list(bucket["pitchers"]) or [fallback_pitcher]
        starters = [
            p
            for p in pitchers
            if getattr(p, "role", None) in ("starter", "SP")
            or getattr(p, "position", None) in ("SP",)
        ]
        if not starters:
            starters = [pitchers[0]]
        starter_ids = {id(p) for p in starters[:5]}
        bullpen = [p for p in pitchers if id(p) not in starter_ids]
        rosters[name] = {
            "team_id": len(rosters) + 1,
            "team_name": name,
            "all_players": batters + pitchers,
            "position_players": batters,
            "pitchers": {"starters": starters[:5], "bullpen": bullpen},
        }
    return rosters


def merge_rosters_for_candidate(
    seed_players: Sequence[Dict[str, Any]], profiles_data: Dict[str, Any]
) -> List[Dict[str, Any]]:
    from backend.database.seed import merge_players_seed

    profile_players = profiles_data.get("players", []) if isinstance(profiles_data, dict) else []
    return merge_players_seed(list(seed_players), profile_players)


# ─── Simulation aggregation ──────────────────────────────────────────────────

def _new_pitch_bucket() -> Dict[str, float]:
    return {
        "pitch_count": 0,
        "swings": 0,
        "whiffs": 0,
        "zone_count": 0,
        "ooz_count": 0,
        "chase_swings": 0,
        "bip": 0,
        "ground_balls": 0,
        "ev_sum": 0.0,
        "ev_count": 0,
    }


def _update_pitch_bucket(
    bucket: Dict[str, float],
    *,
    swing: bool,
    whiff: bool,
    in_zone: bool,
    bip: bool,
    ground_ball: bool,
    ev: Optional[float],
) -> None:
    bucket["pitch_count"] += 1
    bucket["swings"] += int(swing)
    bucket["whiffs"] += int(whiff)
    bucket["zone_count"] += int(in_zone)
    bucket["ooz_count"] += int(not in_zone)
    bucket["chase_swings"] += int(swing and not in_zone)
    bucket["bip"] += int(bip)
    bucket["ground_balls"] += int(ground_ball)
    if ev is not None:
        bucket["ev_sum"] += ev
        bucket["ev_count"] += 1


def _finalize_pitch_bucket(bucket: Dict[str, float]) -> Dict[str, Any]:
    return {
        "pitch_count": int(bucket["pitch_count"]),
        "swing_pct": _pct(bucket["swings"], bucket["pitch_count"]),
        "whiff_pct": _pct(bucket["whiffs"], bucket["swings"]),
        "chase_pct": _pct(bucket["chase_swings"], bucket["ooz_count"]),
        "zone_pct": _pct(bucket["zone_count"], bucket["pitch_count"]),
        "gb_pct": _pct(bucket["ground_balls"], bucket["bip"]),
        "ev_mean": round(bucket["ev_sum"] / bucket["ev_count"], 2) if bucket["ev_count"] else 0.0,
    }


def simulate_league(
    rosters: Dict[str, Dict[str, Any]],
    *,
    sim_pa: int = 2000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Runs deterministic seeded GameEngine PAs and computes league aggregates."""
    from backend.engine.game_engine.main import GameEngine

    names = sorted(rosters.keys())
    home = rosters[names[0]]
    away = rosters[names[1]] if len(names) > 1 else rosters[names[0]]

    pa_count = 0
    k_count = 0
    bb_count = 0
    hbp_count = 0
    hr_count = 0
    hits_count = 0
    doubles = 0
    triples = 0
    singles = 0
    ab_count = 0
    sac_fly = 0
    play_outs = 0

    pitch_count = 0
    swings = 0
    whiffs = 0
    zone_count = 0
    ooz_count = 0
    chase_swings = 0
    bip_count = 0
    gb_count = 0
    evs: List[float] = []
    las: List[float] = []
    sprays: List[float] = []
    radial_misses: List[float] = []
    by_pitch_type: Dict[str, Dict[str, float]] = {}
    by_platoon: Dict[str, Dict[str, float]] = {}
    by_count: Dict[str, Dict[str, float]] = {}

    games_played = 0
    game_seed = int(seed)
    engine = GameEngine(home, away, home.get("team_name", "Home"), away.get("team_name", "Away"), seed=game_seed)
    games_played += 1
    safety_pitches = 0
    max_safety_pitches = max(2000, sim_pa * 30)

    while pa_count < int(sim_pa) and safety_pitches < max_safety_pitches:
        if engine.game_over:
            game_seed += 1
            engine = GameEngine(
                home, away, home.get("team_name", "Home"), away.get("team_name", "Away"), seed=game_seed
            )
            games_played += 1

        pre_balls = int(engine.balls)
        pre_strikes = int(engine.strikes)
        pa_finished = False
        last_pitch_result = None
        while not pa_finished and safety_pitches < max_safety_pitches:
            safety_pitches += 1
            result = engine.pitch()
            if result.get("status") != "success" or "pitch_details" not in result:
                break
            details = result.get("pitch_details") or {}
            gameday = details.get("gameday_packet") or result.get("gameday_packet") or {}
            execution = gameday.get("execution") or {}
            meta = gameday.get("meta") or {}
            pitch_result = details.get("pitch_result")
            decision = details.get("batter_decision")
            actual_zone = str(details.get("actual_zone") or "")
            swing = str(decision).upper() == "SWING"
            whiff = swing and pitch_result == "SWINGING_STRIKE"
            in_zone = bool(actual_zone) and not actual_zone.startswith("chase")
            launch_angle = details.get("launch_angle_deg")
            exit_velocity = details.get("exit_velocity_mph")
            spray_angle = details.get("spray_angle_deg")
            is_bip = pitch_result in ("SINGLE", "DOUBLE", "TRIPLE", "HOME_RUN", "IN_PLAY_OUT", "ERROR")
            is_gb = is_bip and launch_angle is not None and _num(launch_angle, 99.0) <= 10.0

            pitch_count += 1
            swings += int(swing)
            whiffs += int(whiff)
            zone_count += int(in_zone)
            ooz_count += int(not in_zone)
            chase_swings += int(swing and not in_zone)
            if is_bip:
                bip_count += 1
                gb_count += int(is_gb)
                if exit_velocity is not None:
                    evs.append(_num(exit_velocity))
                if launch_angle is not None:
                    las.append(_num(launch_angle))
                if spray_angle is not None:
                    sprays.append(_num(spray_angle))
            miss = execution.get("radialMissInches")
            if miss is not None:
                radial_misses.append(_num(miss))

            pitch_key = str(
                execution.get("pitchId")
                or details.get("pitch_id")
                or details.get("pitch_name")
                or meta.get("pitchName")
                or "Unknown"
            )
            for store, key in (
                (by_pitch_type, pitch_key),
                (
                    by_platoon,
                    f"{meta.get('batterHand', 'R')}_vs_{meta.get('pitcherHand', 'R')}",
                ),
                (by_count, f"{pre_balls}-{pre_strikes}"),
            ):
                bucket = store.get(key)
                if bucket is None:
                    bucket = _new_pitch_bucket()
                    store[key] = bucket
                _update_pitch_bucket(
                    bucket,
                    swing=swing,
                    whiff=whiff,
                    in_zone=in_zone,
                    bip=is_bip,
                    ground_ball=is_gb,
                    ev=_num(exit_velocity) if exit_velocity is not None else None,
                )

            last_pitch_result = pitch_result
            pa_finished = int(engine.balls) == 0 and int(engine.strikes) == 0
            if engine.game_over:
                pa_finished = True
            if pa_finished:
                break

        if last_pitch_result is None:
            break

        # Classify plate appearance outcome using pre-pitch count + final result.
        is_k = pre_strikes == 2 and last_pitch_result in ("CALLED_STRIKE", "SWINGING_STRIKE")
        is_bb = pre_balls == 3 and last_pitch_result == "BALL"
        is_hbp = last_pitch_result == "HIT_BY_PITCH"
        recognized_pa = is_k or is_bb or is_hbp or last_pitch_result in (
            "SINGLE",
            "DOUBLE",
            "TRIPLE",
            "HOME_RUN",
            "IN_PLAY_OUT",
            "ERROR",
        )
        if recognized_pa:
            pa_count += 1
            if is_k:
                k_count += 1
                ab_count += 1
            elif is_bb:
                bb_count += 1
            elif is_hbp:
                hbp_count += 1
            elif last_pitch_result == "HOME_RUN":
                hr_count += 1
                hits_count += 1
                ab_count += 1
            elif last_pitch_result in ("SINGLE", "DOUBLE", "TRIPLE"):
                hits_count += 1
                ab_count += 1
                if last_pitch_result == "SINGLE":
                    singles += 1
                elif last_pitch_result == "DOUBLE":
                    doubles += 1
                else:
                    triples += 1
            elif last_pitch_result == "IN_PLAY_OUT":
                ab_count += 1
                play_outs += 1
        elif pa_finished:
            # Defensive fallback for an engine outcome not in the list above.
            pa_count += 1
        if pa_finished and last_pitch_result is None:
            break

    def _percentile(values: List[float], q: float) -> float:
        if not values:
            return 0.0
        arr = sorted(values)
        pos = (len(arr) - 1) * q / 100.0
        lower = int(math.floor(pos))
        upper = int(math.ceil(pos))
        if lower == upper:
            return round(arr[lower], 2)
        frac = pos - lower
        return round(arr[lower] * (1 - frac) + arr[upper] * frac, 2)

    non_hr_hits = hits_count - hr_count
    babip_den = ab_count - k_count - hr_count + sac_fly
    babip = round(non_hr_hits / babip_den, 4) if babip_den > 0 else 0.0
    avg = round(hits_count / ab_count, 4) if ab_count > 0 else 0.0
    total_bases = singles + 2 * doubles + 3 * triples + 4 * hr_count
    slg = round(total_bases / ab_count, 4) if ab_count > 0 else 0.0
    obp_den = ab_count + bb_count + hbp_count + sac_fly
    obp = round((hits_count + bb_count + hbp_count) / obp_den, 4) if obp_den > 0 else 0.0

    ev_mean = round(sum(evs) / len(evs), 2) if evs else 0.0
    la_mean = round(sum(las) / len(las), 2) if las else 0.0
    spray_mean = round(sum(sprays) / len(sprays), 2) if sprays else 0.0
    radial_mean = round(sum(radial_misses) / len(radial_misses), 3) if radial_misses else 0.0

    return {
        "pa": {
            "pa": pa_count,
            "ab": ab_count,
            "k": k_count,
            "bb": bb_count,
            "hbp": hbp_count,
            "hr": hr_count,
            "hits": hits_count,
            "singles": singles,
            "doubles": doubles,
            "triples": triples,
            "sac_fly": sac_fly,
            "k_pct": _pct(k_count, pa_count),
            "bb_pct": _pct(bb_count, pa_count),
            "hbp_pct": _pct(hbp_count, pa_count),
            "hr_pct": _pct(hr_count, pa_count),
            "babip": babip,
            "avg": avg,
            "obp": obp,
            "slg": slg,
            "ops": round(obp + slg, 4),
        },
        "pitch": {
            "pitch_count": pitch_count,
            "swing_count": swings,
            "whiff_count": whiffs,
            "swing_pct": _pct(swings, pitch_count),
            "whiff_pct": _pct(whiffs, swings),
            "chase_pct": _pct(chase_swings, ooz_count),
            "zone_pct": _pct(zone_count, pitch_count),
            "gb_pct": _pct(gb_count, bip_count),
            "bip_count": bip_count,
            "hard_hit_pct": _pct(sum(1 for ev in evs if ev >= 95.0), len(evs)),
            "ev_mean": ev_mean,
            "ev_p50": _percentile(evs, 50),
            "ev_p90": _percentile(evs, 90),
            "la_mean": la_mean,
            "la_p50": _percentile(las, 50),
            "spray_mean": spray_mean,
            "spray_p50": _percentile(sprays, 50),
        },
        "command": {
            "samples": len(radial_misses),
            "radial_miss_mean_in": radial_mean,
            "radial_miss_p50_in": _percentile(radial_misses, 50),
        },
        "by_pitch_type": {k: _finalize_pitch_bucket(v) for k, v in sorted(by_pitch_type.items())},
        "by_platoon": {k: _finalize_pitch_bucket(v) for k, v in sorted(by_platoon.items())},
        "by_count": {k: _finalize_pitch_bucket(v) for k, v in sorted(by_count.items())},
        "simulation": {
            "sim_pa": int(sim_pa),
            "pa_completed": pa_count,
            "pitch_count": pitch_count,
            "games": games_played,
            "seed": int(seed),
        },
    }


# ─── Empirical vs simulated comparison ───────────────────────────────────────

def _get_path(data: Dict[str, Any], path: str, default: float = 0.0) -> float:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return _num(current, default)


def compare_empirical_simulation(
    empirical: Dict[str, Any],
    simulated: Dict[str, Any],
    tolerances: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Compares simulated aggregates to empirical baselines with tolerance bands."""
    tol = dict(DEFAULT_TOLERANCES)
    if tolerances:
        tol.update(tolerances)
    checks: List[Tuple[str, str, str, str]] = [
        ("k_pct", "pa.k_pct", "pa.k_pct", "k_pct"),
        ("bb_pct", "pa.bb_pct", "pa.bb_pct", "bb_pct"),
        ("hr_pct", "pa.hr_pct", "pa.hr_pct", "hr_pct"),
        ("babip", "pa.babip", "pa.babip", "babip"),
        ("whiff_pct", "pitch.whiff_pct", "pitch.whiff_pct", "whiff_pct"),
        ("chase_pct", "pitch.chase_pct", "pitch.chase_pct", "chase_pct"),
        ("zone_pct", "pitch.zone_pct", "pitch.zone_pct", "zone_pct"),
        ("gb_pct", "pitch.gb_pct", "pitch.gb_pct", "gb_pct"),
        ("ev_mean", "pitch.ev_mean", "pitch.ev_mean", "ev_mean"),
        ("la_mean", "pitch.la_mean", "pitch.la_mean", "la_mean"),
        ("spray_mean", "pitch.spray_mean", "pitch.spray_mean", "spray_mean"),
        (
            "command_radial_in",
            "command.radial_rms_in",
            "command.radial_miss_mean_in",
            "command_radial_in",
        ),
    ]
    comparison: Dict[str, Any] = {}
    out_of_band: List[str] = []
    for metric, emp_path, sim_path, tol_key in checks:
        emp_val = _round(_get_path(empirical, emp_path), 4)
        sim_val = _round(_get_path(simulated, sim_path), 4)
        delta = _round(sim_val - emp_val, 4)
        tolerance = _num(tol.get(tol_key), 0.0)
        within = abs(delta) <= tolerance
        if not within:
            out_of_band.append(metric)
        comparison[metric] = {
            "empirical": emp_val,
            "simulated": sim_val,
            "delta": delta,
            "tolerance": tolerance,
            "within_band": within,
        }
    return {"metrics": comparison, "out_of_band": out_of_band}


def compare_segments(
    empirical: Dict[str, Any],
    simulated: Dict[str, Any],
    *,
    min_samples: int = 5,
    tolerances: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Compares pitch-type/platoon/count segment rates where samples overlap."""
    seg_tolerances = {
        "whiff_pct": 18.0,
        "chase_pct": 25.0,
        "zone_pct": 18.0,
        "gb_pct": 22.0,
    }
    if tolerances:
        seg_tolerances.update(tolerances)
    metric_keys = ("whiff_pct", "chase_pct", "zone_pct", "gb_pct")

    def _compare_maps(emp_map: Dict[str, Any], sim_map: Dict[str, Any]) -> Dict[str, Any]:
        metrics_out: Dict[str, Any] = {}
        out: List[str] = []
        for key in sorted(set(emp_map.keys()) & set(sim_map.keys())):
            emp_entry = emp_map.get(key) or {}
            sim_entry = sim_map.get(key) or {}
            emp_n = int(_num(emp_entry.get("pitch_count"), 0.0))
            sim_n = int(_num(sim_entry.get("pitch_count"), 0.0))
            if emp_n < min_samples or sim_n < min_samples:
                continue
            for metric in metric_keys:
                if metric not in emp_entry or metric not in sim_entry:
                    continue
                emp_val = _round(emp_entry.get(metric), 4)
                sim_val = _round(sim_entry.get(metric), 4)
                delta = _round(sim_val - emp_val, 4)
                tol = _num(seg_tolerances.get(metric), 20.0)
                within = abs(delta) <= tol
                label = f"{key}.{metric}"
                metrics_out[label] = {
                    "empirical": emp_val,
                    "simulated": sim_val,
                    "delta": delta,
                    "tolerance": tol,
                    "within_band": within,
                    "samples": {"empirical": emp_n, "simulated": sim_n},
                }
                if not within:
                    out.append(label)
        return {"metrics": metrics_out, "out_of_band": out}

    # Aggregate empirical pitch-type entries by engine pitch id (e.g. FF+FA -> 4SFB).
    emp_by_id: Dict[str, Dict[str, Any]] = {}
    for code, info in (empirical.get("pitch_types") or {}).items():
        if not isinstance(info, dict):
            continue
        pid = str(info.get("id") or code)
        n = _num(info.get("pitch_count"), 0.0)
        acc = emp_by_id.setdefault(
            pid,
            {
                "pitch_count": 0.0,
                "whiff_pct": 0.0,
                "chase_pct": 0.0,
                "zone_pct": 0.0,
                "gb_pct": 0.0,
            },
        )
        acc["pitch_count"] += n
        for metric in metric_keys:
            acc[metric] += _num(info.get(metric), 0.0) * n
    for acc in emp_by_id.values():
        total = acc["pitch_count"]
        if total > 0:
            for metric in metric_keys:
                acc[metric] = round(acc[metric] / total, 2)

    return {
        "pitch_types": _compare_maps(emp_by_id, simulated.get("by_pitch_type", {})),
        "platoons": _compare_maps(
            empirical.get("by_platoon", {}), simulated.get("by_platoon", {})
        ),
        "counts": _compare_maps(
            empirical.get("by_count", {}), simulated.get("by_count", {})
        ),
    }


# ─── Artifact assembly ───────────────────────────────────────────────────────

def _profile_player_flags(profiles_data: Dict[str, Any]) -> Dict[str, Any]:
    players = profiles_data.get("players", []) if isinstance(profiles_data, dict) else []
    thresholds = profiles_data.get("thresholds", {}) if isinstance(profiles_data, dict) else {}
    below_threshold: List[Dict[str, Any]] = []
    missing_fields: List[Dict[str, Any]] = []
    statcast_count = 0
    fallback_count = 0

    def _entry_ok(profile: Dict[str, Any]) -> bool:
        for key in ("name", "source", "ratings", "season_stats"):
            if key not in profile:
                return False
        if profile.get("source") == "statcast":
            is_pitcher = bool(profile.get("arsenal")) or str(profile.get("role", "")).lower() in (
                "pitcher",
                "starter",
            )
            if is_pitcher:
                return bool(profile.get("arsenal")) and bool(profile.get("motion_bio"))
            return bool(profile.get("zone_xwoba"))
        return True

    for profile in players:
        if not isinstance(profile, dict):
            continue
        source = profile.get("source")
        if source == "statcast":
            statcast_count += 1
        else:
            fallback_count += 1
        confidence = _num(profile.get("confidence", 0.0))
        sample = profile.get("sample_size") or {}
        min_pitcher = _num(thresholds.get("min_pitcher_pitches"), 50.0)
        min_batter = _num(thresholds.get("min_batter_pa"), 50.0)
        is_pitcher = bool(profile.get("arsenal")) or str(profile.get("role", "")).lower() in (
            "pitcher",
            "starter",
        )
        low = source != "statcast" or confidence < 1.0
        if is_pitcher and _num(sample.get("pitches"), 0.0) < min_pitcher:
            low = True
        if not is_pitcher and _num(sample.get("pa"), 0.0) < min_batter:
            low = True
        if low:
            below_threshold.append(
                {
                    "name": profile.get("name"),
                    "mlb_id": profile.get("mlb_id"),
                    "source": source,
                    "confidence": confidence,
                    "sample_size": sample,
                    "reasons": profile.get("fallback_reasons", []),
                }
            )
        if not _entry_ok(profile):
            missing_fields.append(
                {
                    "name": profile.get("name"),
                    "mlb_id": profile.get("mlb_id"),
                    "source": source,
                }
            )
    return {
        "total": len(players),
        "statcast": statcast_count,
        "fallback": fallback_count,
        "below_threshold": below_threshold,
        "missing_fields": missing_fields,
    }


def validate_profiles(
    profiles_data: Dict[str, Any],
    *,
    seed_players: Sequence[Dict[str, Any]],
    sim_pa: int = 2000,
    random_seed: int = 42,
    tolerances: Optional[Dict[str, float]] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds the calibration artifact comparing baseline and candidate profiles."""
    empirical = profiles_data.get("league_baselines") or profiles_data.get("league") or {}
    if not empirical:
        raise ValueError("Profiles artifact has no league_baselines section")

    baseline_players = [dict(p) for p in seed_players]
    baseline_rosters = build_team_rosters(baseline_players)
    baseline_sim = simulate_league(baseline_rosters, sim_pa=sim_pa, seed=random_seed)
    baseline_cmp = compare_empirical_simulation(empirical, baseline_sim, tolerances)
    baseline_segments = compare_segments(empirical, baseline_sim)

    candidate_data: Dict[str, Any] = {
        "simulation": None,
        "comparison": None,
        "segments": None,
        "out_of_band": [],
        "skipped": True,
    }
    status = "warn" if baseline_cmp["out_of_band"] else "pass"
    if profiles_data.get("players"):
        candidate_players = merge_rosters_for_candidate(seed_players, profiles_data)
        candidate_rosters = build_team_rosters(candidate_players)
        candidate_sim = simulate_league(candidate_rosters, sim_pa=sim_pa, seed=random_seed)
        candidate_cmp = compare_empirical_simulation(empirical, candidate_sim, tolerances)
        candidate_segments = compare_segments(empirical, candidate_sim)
        candidate_data = {
            "simulation": candidate_sim,
            "comparison": candidate_cmp,
            "segments": candidate_segments,
            "out_of_band": candidate_cmp["out_of_band"],
            "skipped": False,
        }
        status = "pass" if not candidate_cmp["out_of_band"] else "warn"

    artifact = {
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "source": "statcast_profiles_validation",
        "generated_at": generated_at
        or datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "provenance": {
            "profiles_schema_version": profiles_data.get("schema_version", PROFILE_SCHEMA_VERSION),
            "fetched_at": profiles_data.get("fetched_at"),
            "date_range": profiles_data.get("date_range"),
            "row_count": profiles_data.get("row_count"),
            "pa_count": profiles_data.get("pa_count"),
        },
        "tolerances": {**DEFAULT_TOLERANCES, **(tolerances or {})},
        "empirical": empirical,
        "baseline": {
            "simulation": baseline_sim,
            "comparison": baseline_cmp,
            "segments": baseline_segments,
            "out_of_band": baseline_cmp["out_of_band"],
        },
        "candidate": candidate_data,
        "players": _profile_player_flags(profiles_data),
        "status": status,
        "out_of_band": candidate_data.get("out_of_band", baseline_cmp["out_of_band"]),
    }
    return artifact


def write_calibration_artifact(artifact: Dict[str, Any], output_path: Any) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(artifact, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return path


def write_markdown_report(artifact: Dict[str, Any], output_path: Any) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Statcast Calibration Report",
        "",
        f"- Status: **{artifact.get('status')}**",
        f"- Generated: {artifact.get('generated_at')}",
        f"- Rows: {artifact.get('provenance', {}).get('row_count')}",
        "",
        "## Candidate comparison",
        "",
        "| Metric | Empirical | Simulated | Delta | Tolerance | In band |",
        "| :--- | ---: | ---: | ---: | ---: | :--- |",
    ]
    candidate_cmp = (artifact.get("candidate") or {}).get("comparison") or {}
    metrics = candidate_cmp.get("metrics") or (artifact.get("baseline", {}).get("comparison", {}).get("metrics") or {})
    for name, row in metrics.items():
        lines.append(
            f"| {name} | {row.get('empirical')} | {row.get('simulated')} | "
            f"{row.get('delta')} | ±{row.get('tolerance')} | "
            f"{'yes' if row.get('within_band') else 'NO'} |"
        )
    players = artifact.get("players", {})
    lines.extend(
        [
            "",
            "## Players",
            "",
            f"- Total: {players.get('total')}",
            f"- Statcast: {players.get('statcast')}",
            f"- Fallback: {players.get('fallback')}",
            f"- Below threshold: {len(players.get('below_threshold', []))}",
            f"- Missing fields: {len(players.get('missing_fields', []))}",
            "",
        ]
    )
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate Statcast profiles against simulated runs.")
    parser.add_argument("--profiles", default=str(DEFAULT_PROFILES))
    parser.add_argument("--seed", default=str(DEFAULT_SEED))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--sim-pa", type=int, default=2000)
    parser.add_argument("--rng-seed", type=int, default=42)
    parser.add_argument("--skip-candidate", action="store_true")
    parser.add_argument("--markdown-out", default=None)
    args = parser.parse_args(argv)

    profiles_path = Path(args.profiles)
    if not profiles_path.exists():
        raise SystemExit(f"Profiles file not found: {profiles_path}")
    profiles_data = _load_json(profiles_path)
    seed_data = _load_json(args.seed)
    seed_players = seed_data.get("players", []) if isinstance(seed_data, dict) else []
    if args.skip_candidate:
        profiles_data = dict(profiles_data)
        profiles_data["players"] = []

    artifact = validate_profiles(
        profiles_data,
        seed_players=seed_players,
        sim_pa=args.sim_pa,
        random_seed=args.rng_seed,
    )
    output = write_calibration_artifact(artifact, args.out)
    print(f"Wrote {output} (status={artifact['status']})")
    print(
        "Baseline out-of-band: {baseline}; candidate out-of-band: {candidate}".format(
            baseline=", ".join(artifact["baseline"]["out_of_band"]) or "none",
            candidate=", ".join(artifact.get("candidate", {}).get("out_of_band", [])) or "none",
        )
    )
    if args.markdown_out:
        print(f"Wrote {write_markdown_report(artifact, args.markdown_out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
