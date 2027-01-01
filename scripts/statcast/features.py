"""
Feature extraction and league-baseline math for Statcast pitch data.

All functions operate on the canonical DataFrame produced by
scripts/statcast/normalize.py and return plain Python dict/list values so the
profile builder can serialize deterministic JSON artifacts.
"""

import math
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

# ─── Constants ───────────────────────────────────────────────────────────────

ZONE_X_MIN = -17.0 / 24.0
ZONE_X_MAX = 17.0 / 24.0
ZONE_Z_BOT = 1.50
ZONE_Z_TOP = 3.50

LEAGUE_AVG_SLG = 0.400
LEAGUE_AVG_XWOBA = 0.315

ZONE_NAMES = (
    "upper-in",
    "upper-middle",
    "upper-away",
    "middle-in",
    "heart",
    "middle-away",
    "lower-in",
    "lower-middle",
    "lower-away",
    "chase-high",
    "chase-low",
    "chase-in",
    "chase-away",
)

INNER_ZONE_NAMES = ZONE_NAMES[:9]
CHASE_ZONE_NAMES = ZONE_NAMES[9:]

SWING_DESCRIPTIONS = frozenset(
    {
        "swinging_strike",
        "swinging_strike_blocked",
        "foul",
        "foul_tip",
        "foul_bunt",
        "hit_into_play",
        "hit_into_play_no_out",
        "hit_into_play_score",
        "missed_bunt",
    }
)
MISS_DESCRIPTIONS = frozenset(
    {"swinging_strike", "swinging_strike_blocked", "missed_bunt"}
)
IN_PLAY_DESCRIPTIONS = frozenset(
    {"hit_into_play", "hit_into_play_no_out", "hit_into_play_score"}
)

# Events that end a plate appearance (as opposed to baserunning-only events
# attached to a pitch row).
NON_PA_EVENTS = frozenset(
    {
        "wild_pitch",
        "passed_ball",
        "balk",
        "game",
    }
)
NON_PA_EVENT_PREFIXES = (
    "caught_stealing",
    "pickoff",
    "stolen_base",
)

NON_AB_EVENTS = frozenset(
    {
        "walk",
        "intentional_walk",
        "hit_by_pitch",
        "catcher_interference",
        "sac_bunt",
        "sac_bunt_double_play",
        "sac_fly",
        "sac_fly_double_play",
    }
)
SAC_FLY_EVENTS = frozenset({"sac_fly", "sac_fly_double_play"})
HIT_EVENT_BASES = {
    "single": 1.0,
    "double": 2.0,
    "triple": 3.0,
    "home_run": 4.0,
}

# Statcast zones 1-9 form a fixed 3x3 grid (catcher/center-field view). Zone
# centers are used only as a command-residual reference frame; batter-relative
# in/away labels are applied separately in classify_plate_zone.
_ZONE_COL_X = (
    ZONE_X_MIN + (ZONE_X_MAX - ZONE_X_MIN) / 6.0,
    0.0,
    ZONE_X_MAX - (ZONE_X_MAX - ZONE_X_MIN) / 6.0,
)
_ZONE_ROW_Z = (
    ZONE_Z_TOP - (ZONE_Z_TOP - ZONE_Z_BOT) / 6.0,
    2.50,
    ZONE_Z_BOT + (ZONE_Z_TOP - ZONE_Z_BOT) / 6.0,
)
SAVANT_ZONE_CENTERS: Dict[int, tuple] = {
    1: (_ZONE_COL_X[0], _ZONE_ROW_Z[0]),
    2: (_ZONE_COL_X[1], _ZONE_ROW_Z[0]),
    3: (_ZONE_COL_X[2], _ZONE_ROW_Z[0]),
    4: (_ZONE_COL_X[0], _ZONE_ROW_Z[1]),
    5: (_ZONE_COL_X[1], _ZONE_ROW_Z[1]),
    6: (_ZONE_COL_X[2], _ZONE_ROW_Z[1]),
    7: (_ZONE_COL_X[0], _ZONE_ROW_Z[2]),
    8: (_ZONE_COL_X[1], _ZONE_ROW_Z[2]),
    9: (_ZONE_COL_X[2], _ZONE_ROW_Z[2]),
}

# Inverse of engine command -> max error radius tiers (gameday_math.py).
_COMMAND_RADIUS_TIERS: List[tuple] = [
    (3.0, 99.0),
    (3.75, 90.0),
    (4.5, 82.0),
    (9.0, 68.0),
    (13.5, 55.0),
    (21.0, 40.0),
]

SPRAY_ORIGIN_X = 125.42
SPRAY_ORIGIN_Y = 198.27


# ─── Generic helpers ─────────────────────────────────────────────────────────

def _num(value: Any, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return v


def _round(value: Any, ndigits: int = 4) -> float:
    return round(_num(value), ndigits)


def _pct(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return round(100.0 * float(numerator) / float(denominator), 2)


def _numeric_col(df: pd.DataFrame, name: str) -> pd.Series:
    series = df.get(name)
    if series is None:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(series, errors="coerce")


def _perc(values: Iterable[float], q: float) -> float:
    arr = np.asarray(
        [float(v) for v in values if v is not None and not pd.isna(v)],
        dtype=float,
    )
    if arr.size == 0:
        return 0.0
    return round(float(np.percentile(arr, q)), 3)


def circular_mean_deg(values: Iterable[float]) -> float:
    """Circular mean for angles in degrees, returned in [0, 360)."""
    arr = np.asarray(
        [float(v) for v in values if v is not None and not pd.isna(v)],
        dtype=float,
    )
    if arr.size == 0:
        return 0.0
    radians = np.radians(arr)
    mean_angle = math.degrees(
        math.atan2(float(np.mean(np.sin(radians))), float(np.mean(np.cos(radians))))
    )
    return round(mean_angle % 360.0, 1)


def _event_series(df: pd.DataFrame) -> pd.Series:
    series = df.get("events")
    if series is None:
        return pd.Series(pd.NA, index=df.index, dtype="string")
    return series.astype("string").str.strip().str.lower()


def _description_series(df: pd.DataFrame) -> pd.Series:
    series = df.get("description")
    if series is None:
        return pd.Series(pd.NA, index=df.index, dtype="string")
    return series.astype("string").str.strip().str.lower()


def is_pa_event_series(events: pd.Series) -> pd.Series:
    ev = events.astype("string").str.strip().str.lower()
    valid = ev.notna() & (ev != "")
    non_pa = ev.isin(NON_PA_EVENTS)
    for prefix in NON_PA_EVENT_PREFIXES:
        non_pa = non_pa | ev.str.startswith(prefix, na=False)
    return valid & ~non_pa


def is_pa_mask(df: pd.DataFrame) -> pd.Series:
    """Boolean mask of rows that end a plate appearance."""
    return is_pa_event_series(_event_series(df))


# ─── Pitch outcome metrics ───────────────────────────────────────────────────

def spray_angle_deg(hc_x: Any, hc_y: Any) -> float:
    """Converts Savant hit coordinates to spray angle (positive = right field)."""
    x = _num(hc_x, default=SPRAY_ORIGIN_X)
    y = _num(hc_y, default=SPRAY_ORIGIN_Y)
    angle = math.degrees(math.atan2(x - SPRAY_ORIGIN_X, SPRAY_ORIGIN_Y - y))
    return round(angle, 2)


def spray_angle_series(df: pd.DataFrame) -> pd.Series:
    hc_x = _numeric_col(df, "hc_x")
    hc_y = _numeric_col(df, "hc_y")
    dx = hc_x - SPRAY_ORIGIN_X
    dy = SPRAY_ORIGIN_Y - hc_y
    return np.degrees(np.arctan2(dx, dy))


def add_pitch_flags(df: pd.DataFrame) -> pd.DataFrame:
    """Returns derived boolean/float columns used by feature calculations."""
    desc = _description_series(df)
    ev = _event_series(df)
    zone = _numeric_col(df, "zone")
    bb_type = df.get("bb_type")
    bb = (
        bb_type.astype("string").str.strip().str.lower().str.replace(" ", "_")
        if bb_type is not None
        else pd.Series(pd.NA, index=df.index, dtype="string")
    )
    flags = pd.DataFrame(index=df.index)
    flags["is_zone"] = zone.between(1, 9).fillna(False)
    flags["is_out_of_zone"] = zone.between(11, 14).fillna(False)
    flags["is_swing"] = desc.isin(SWING_DESCRIPTIONS).fillna(False)
    flags["is_whiff"] = desc.isin(MISS_DESCRIPTIONS).fillna(False)
    in_play_event = is_pa_event_series(ev) & ~ev.isin(
        set(NON_AB_EVENTS)
        | {
            "strikeout",
            "strikeout_double_play",
            "strikeout_triple_play",
        }
    )
    flags["is_pa"] = is_pa_event_series(ev)
    flags["is_bip"] = (
        desc.isin(IN_PLAY_DESCRIPTIONS)
        | (bb.isin(["ground_ball", "fly_ball", "line_drive", "popup"]) & ~desc.str.contains("foul", na=False))
        | in_play_event
    )
    flags["is_ground_ball"] = bb.eq("ground_ball")
    flags["is_bb_event"] = ev.eq("walk") | ev.eq("intentional_walk")
    flags["is_k_event"] = ev.str.startswith("strikeout", na=False)
    flags["is_hr_event"] = ev.eq("home_run")
    flags["is_hbp_event"] = ev.eq("hit_by_pitch")
    flags["is_hit_event"] = ev.isin(["single", "double", "triple", "home_run"])
    return flags


def pitch_metrics(df: pd.DataFrame) -> Dict[str, Any]:
    """Computes pitch-level outcome rates (percentages for display metrics)."""
    if df is None or len(df) == 0:
        return {
            "pitch_count": 0,
            "swing_count": 0,
            "whiff_count": 0,
            "swing_pct": 0.0,
            "whiff_pct": 0.0,
            "chase_pct": 0.0,
            "zone_pct": 0.0,
            "gb_pct": 0.0,
            "bip_count": 0,
            "hard_hit_pct": 0.0,
            "ev_mean": 0.0,
            "ev_p50": 0.0,
            "ev_p90": 0.0,
            "la_mean": 0.0,
            "la_p50": 0.0,
            "spray_mean": 0.0,
            "spray_p50": 0.0,
        }

    flags = add_pitch_flags(df)
    pitch_count = len(df)
    swings = int(flags["is_swing"].sum())
    whiffs = int((flags["is_swing"] & flags["is_whiff"]).sum())
    zone_count = int(flags["is_zone"].sum())
    ooz_count = int(flags["is_out_of_zone"].sum())
    chase_swings = int((flags["is_swing"] & flags["is_out_of_zone"]).sum())
    bip = flags["is_bip"] & ~flags["is_k_event"] & ~flags["is_bb_event"]
    bip_count = int(bip.sum())

    launch_speed = _numeric_col(df, "launch_speed")
    launch_angle = _numeric_col(df, "launch_angle")
    spray = spray_angle_series(df)
    ev_values = launch_speed[bip].dropna()
    la_values = launch_angle[bip].dropna()
    spray_values = spray[bip].dropna()

    bb_type = df.get("bb_type")
    if bb_type is not None:
        bb = bb_type.astype("string").str.strip().str.lower().str.replace(" ", "_")
        gb_mask = flags["is_ground_ball"]
        # Fallback if bb_type is absent on a BIP but launch angle is low.
        gb_mask = gb_mask | (bb.isna() & bip & (launch_angle <= 10.0))
    else:
        gb_mask = bip & (launch_angle <= 10.0)
    gb_count = int((gb_mask & bip).sum())

    hard_hit = int((ev_values >= 95.0).sum())

    return {
        "pitch_count": int(pitch_count),
        "swing_count": swings,
        "whiff_count": whiffs,
        "swing_pct": _pct(swings, pitch_count),
        "whiff_pct": _pct(whiffs, swings),
        "chase_pct": _pct(chase_swings, ooz_count),
        "zone_pct": _pct(zone_count, pitch_count),
        "gb_pct": _pct(gb_count, bip_count),
        "bip_count": bip_count,
        "hard_hit_pct": _pct(hard_hit, len(ev_values)),
        "ev_mean": round(float(ev_values.mean()), 2) if len(ev_values) else 0.0,
        "ev_p50": _perc(ev_values, 50),
        "ev_p90": _perc(ev_values, 90),
        "la_mean": round(float(la_values.mean()), 2) if len(la_values) else 0.0,
        "la_p50": _perc(la_values, 50),
        "spray_mean": round(float(spray_values.mean()), 2) if len(spray_values) else 0.0,
        "spray_p50": _perc(spray_values, 50),
    }


def batted_ball_distributions(df: pd.DataFrame) -> Dict[str, Any]:
    """EV / launch-angle / spray percentile summary on batted balls."""
    if df is None or len(df) == 0:
        empty = {f"p{q}": 0.0 for q in (10, 25, 50, 75, 90)}
        return {"ev": dict(empty), "launch_angle": dict(empty), "spray_angle": dict(empty), "sample_size": 0}
    flags = add_pitch_flags(df)
    bip = flags["is_bip"] & ~flags["is_k_event"] & ~flags["is_bb_event"]
    launch_speed = _numeric_col(df, "launch_speed")
    launch_angle = _numeric_col(df, "launch_angle")
    spray = spray_angle_series(df)
    ev = launch_speed[bip].dropna()
    la = launch_angle[bip].dropna()
    sp = spray[bip].dropna()

    def _dist(series: pd.Series) -> Dict[str, float]:
        out = {}
        for q in (10, 25, 50, 75, 90):
            out[f"p{q}"] = _perc(series, q)
        return out

    return {
        "ev": _dist(ev),
        "launch_angle": _dist(la),
        "spray_angle": _dist(sp),
        "sample_size": int(len(ev)),
    }


def pa_summary(df: pd.DataFrame) -> Dict[str, Any]:
    """Plate-appearance outcome summary (K%, BB%, HR%, BABIP, etc.)."""
    if df is None or len(df) == 0:
        return {
            "pa": 0,
            "ab": 0,
            "k": 0,
            "bb": 0,
            "hbp": 0,
            "hr": 0,
            "hits": 0,
            "singles": 0,
            "doubles": 0,
            "triples": 0,
            "sac_fly": 0,
            "k_pct": 0.0,
            "bb_pct": 0.0,
            "hbp_pct": 0.0,
            "hr_pct": 0.0,
            "babip": 0.0,
            "avg": 0.0,
            "obp": 0.0,
            "slg": 0.0,
            "ops": 0.0,
        }
    ev = _event_series(df)
    pa_mask = is_pa_event_series(ev)
    ev_pa = ev[pa_mask]
    pa = int(len(ev_pa))
    if pa == 0:
        return pa_summary(pd.DataFrame(index=df.index[:0]))

    k = int(ev_pa.str.startswith("strikeout", na=False).sum())
    bb = int(ev_pa.isin(["walk", "intentional_walk"]).sum())
    hbp = int(ev_pa.eq("hit_by_pitch").sum())
    hr = int(ev_pa.eq("home_run").sum())
    singles = int(ev_pa.eq("single").sum())
    doubles = int(ev_pa.eq("double").sum())
    triples = int(ev_pa.eq("triple").sum())
    hits = singles + doubles + triples + hr
    sf = int(ev_pa.isin(SAC_FLY_EVENTS).sum())
    non_ab = int(ev_pa.isin(NON_AB_EVENTS).sum())
    ab = max(0, pa - non_ab)
    sac = int(
        ev_pa.isin(
            {
                "sac_fly",
                "sac_fly_double_play",
                "sac_bunt",
                "sac_bunt_double_play",
            }
        ).sum()
    )
    total_bases = singles + 2 * doubles + 3 * triples + 4 * hr
    babip_den = ab - k - hr + sf
    babip = round((hits - hr) / babip_den, 4) if babip_den > 0 else 0.0
    avg = round(hits / ab, 4) if ab > 0 else 0.0
    obp_den = ab + bb + hbp + sf
    obp = round((hits + bb + hbp) / obp_den, 4) if obp_den > 0 else 0.0
    slg = round(total_bases / ab, 4) if ab > 0 else 0.0
    return {
        "pa": pa,
        "ab": ab,
        "k": k,
        "bb": bb,
        "hbp": hbp,
        "hr": hr,
        "hits": hits,
        "singles": singles,
        "doubles": doubles,
        "triples": triples,
        "sac_fly": sf,
        "k_pct": _pct(k, pa),
        "bb_pct": _pct(bb, pa),
        "hbp_pct": _pct(hbp, pa),
        "hr_pct": _pct(hr, pa),
        "babip": babip,
        "avg": avg,
        "obp": obp,
        "slg": slg,
        "ops": round(obp + slg, 4),
    }


# ─── Command residuals & ratings ─────────────────────────────────────────────

def zone_residuals(df: pd.DataFrame) -> pd.DataFrame:
    """Plate-location residuals relative to the fixed Savant zone centers (ft/in)."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=["dx_ft", "dz_ft", "dx_in", "dz_in", "radial_in"])
    zone = _numeric_col(df, "zone")
    plate_x = _numeric_col(df, "plate_x")
    plate_z = _numeric_col(df, "plate_z")
    mask = zone.isin(SAVANT_ZONE_CENTERS.keys()) & plate_x.notna() & plate_z.notna()
    zvals = zone[mask].astype(int)
    cx = zvals.map(lambda z: SAVANT_ZONE_CENTERS[z][0])
    cz = zvals.map(lambda z: SAVANT_ZONE_CENTERS[z][1])
    dx_ft = plate_x[mask].astype(float) - cx.astype(float)
    dz_ft = plate_z[mask].astype(float) - cz.astype(float)
    out = pd.DataFrame(
        {
            "dx_ft": dx_ft,
            "dz_ft": dz_ft,
            "dx_in": dx_ft * 12.0,
            "dz_in": dz_ft * 12.0,
            "radial_in": np.sqrt(dx_ft * dx_ft + dz_ft * dz_ft) * 12.0,
        }
    )
    return out


def command_summary(df: pd.DataFrame) -> Dict[str, Any]:
    """Summarizes within-zone location residuals (command dispersion proxy)."""
    residuals = zone_residuals(df)
    n = int(len(residuals))
    if n == 0:
        return {
            "samples": 0,
            "radial_rms_in": 0.0,
            "sigma_x_in": 0.0,
            "sigma_z_in": 0.0,
            "covariance": [[0.0, 0.0], [0.0, 0.0]],
            "spread_in": 0.0,
        }
    dx = residuals["dx_in"].to_numpy(dtype=float)
    dz = residuals["dz_in"].to_numpy(dtype=float)
    var_x = float(np.var(dx, ddof=1)) if n > 1 else 0.0
    var_z = float(np.var(dz, ddof=1)) if n > 1 else 0.0
    cov_xz = float(np.cov(dx, dz, ddof=1)[0, 1]) if n > 1 else 0.0
    radial_rms = float(np.sqrt(np.mean(np.square(dx) + np.square(dz))))
    spread = math.sqrt(max(0.0, (var_x + var_z) / 2.0))
    return {
        "samples": n,
        "radial_rms_in": round(radial_rms, 3),
        "sigma_x_in": round(math.sqrt(max(0.0, var_x)), 3),
        "sigma_z_in": round(math.sqrt(max(0.0, var_z)), 3),
        "covariance": [
            [round(var_x, 3), round(cov_xz, 3)],
            [round(cov_xz, 3), round(var_z, 3)],
        ],
        "spread_in": round(spread, 3),
    }


def max_error_radius_for_command(command_rating: float) -> float:
    """Interpolates max error radius (inches) for a command rating (engine mirror)."""
    tiers = [(99.0, 3.0), (90.0, 3.75), (82.0, 4.5), (68.0, 9.0), (55.0, 13.5), (40.0, 21.0)]
    command = max(40.0, min(99.0, _num(command_rating, 75.0)))
    for i in range(len(tiers) - 1):
        high_cmd, high_radius = tiers[i]
        low_cmd, low_radius = tiers[i + 1]
        if low_cmd <= command <= high_cmd:
            span = high_cmd - low_cmd
            if span <= 0:
                return round(high_radius, 3)
            t = (high_cmd - command) / span
            return round(high_radius + (low_radius - high_radius) * t, 3)
    return round(tiers[-1][1], 3)


def command_rating_from_spread_in(spread_in: float) -> float:
    """
    Maps location residual spread (inches) to a 40-99 command rating.

    Uses engine radius = 2.5 * spread and inverts the command tier table from
    gameday_math.py so profile command ratings track engine dispersion.
    """
    spread = max(0.0, _num(spread_in, 0.0))
    radius = max(3.0, min(21.0, spread * 2.5))
    tiers = _COMMAND_RADIUS_TIERS
    if radius <= tiers[0][0]:
        return tiers[0][1]
    if radius >= tiers[-1][0]:
        return tiers[-1][1]
    for i in range(len(tiers) - 1):
        r_low, cmd_high = tiers[i]
        r_high, cmd_low = tiers[i + 1]
        if r_low <= radius <= r_high:
            span = r_high - r_low
            t = (radius - r_low) / span if span > 0 else 0.0
            return round(cmd_high + (cmd_low - cmd_high) * t, 1)
    return 70.0


# ─── Zone bucketing (batter-relative) ────────────────────────────────────────

def classify_plate_zone(
    plate_x: float,
    plate_z: float,
    bats: str = "R",
    sz_top: Optional[float] = None,
    sz_bot: Optional[float] = None,
) -> str:
    """
    Classifies a pitch location into the engine's 13 batter-relative zones.

    For a RHB (stands on the -X/third-base side) the inside edge is -X and the
    away edge is +X. For a LHB the mirror holds: inside is +X, away is -X.
    Chase zones follow the same handedness convention (chase-away is outside
    the plate on the batter's away side).
    """
    x = _num(plate_x, 0.0)
    z = _num(plate_z, 2.5)
    top = _num(sz_top, ZONE_Z_TOP) if sz_top is not None else ZONE_Z_TOP
    bot = _num(sz_bot, ZONE_Z_BOT) if sz_bot is not None else ZONE_Z_BOT
    if top <= bot:
        top, bot = ZONE_Z_TOP, ZONE_Z_BOT
    half_width = ZONE_X_MAX
    in_sign = -1.0 if str(bats or "R").upper().startswith("R") else 1.0

    in_zone = abs(x) <= half_width and bot <= z <= top
    if in_zone:
        # Vertical third
        row_frac = (z - bot) / (top - bot)
        if row_frac >= 2.0 / 3.0:
            row = "upper"
        elif row_frac >= 1.0 / 3.0:
            row = "middle"
        else:
            row = "lower"
        # Horizontal third relative to batter side
        third = in_sign * x / (half_width / 3.0)
        if third >= 1.0:
            col = "in"
        elif third <= -1.0:
            col = "away"
        else:
            col = "middle"
        if row == "middle" and col == "middle":
            return "heart"
        return f"{row}-{col}"

    # Out of zone: prioritize high/low bands, then side.
    if z > top:
        return "chase-high"
    if z < bot:
        return "chase-low"
    if abs(x) > half_width:
        return "chase-in" if in_sign * x > 0 else "chase-away"
    # Degenerate location outside z band handled above; fallback.
    return "chase-high" if z >= (bot + top) / 2.0 else "chase-low"


def zone_names_for_rows(df: pd.DataFrame, default_bats: str = "R") -> pd.Series:
    """Vectorized batter-relative zone labels for canonical/raw pitch rows."""
    if df is None or len(df) == 0:
        return pd.Series(dtype=object)
    plate_x = pd.to_numeric(df.get("plate_x"), errors="coerce")
    plate_z = pd.to_numeric(df.get("plate_z"), errors="coerce")
    stand = df.get("stand")
    sz_top = pd.to_numeric(df.get("sz_top"), errors="coerce") if df.get("sz_top") is not None else pd.Series(np.nan, index=df.index)
    sz_bot = pd.to_numeric(df.get("sz_bot"), errors="coerce") if df.get("sz_bot") is not None else pd.Series(np.nan, index=df.index)

    names: List[str] = []
    for idx in df.index:
        bats = stand.loc[idx] if stand is not None else np.nan
        if not isinstance(bats, str) or bats.strip().upper() not in ("L", "R"):
            bats = default_bats
        top = sz_top.loc[idx]
        bot = sz_bot.loc[idx]
        names.append(
            classify_plate_zone(
                plate_x.loc[idx],
                plate_z.loc[idx],
                bats=str(bats).upper(),
                sz_top=None if pd.isna(top) else float(top),
                sz_bot=None if pd.isna(bot) else float(bot),
            )
        )
    return pd.Series(names, index=df.index, dtype=object)


def _zone_label(xwoba: float, league_avg_xwoba: float = LEAGUE_AVG_XWOBA) -> str:
    if league_avg_xwoba > 0:
        ratio = xwoba / league_avg_xwoba
        if ratio >= 1.15:
            return "Hot"
        if ratio <= 0.85:
            return "Cold"
    return "Neutral"


def _zone_color(label: str) -> str:
    if label == "Hot":
        return "#EF4444"
    if label == "Cold":
        return "#3B82F6"
    return "#6B7280"


def _extract_xwoba_series(df: pd.DataFrame) -> pd.Series:
    if "xwoba" in df.columns:
        return pd.to_numeric(df["xwoba"], errors="coerce")
    est = _numeric_col(df, "estimated_woba_using_speedangle")
    woba_val = _numeric_col(df, "woba_value")
    return est.where(est.notna(), woba_val)


def batter_zone_stats(
    df: pd.DataFrame,
    bats: str = "R",
    *,
    min_zone_bip: int = 20,
    shrink_k: int = 25,
    league_avg_xwoba: float = LEAGUE_AVG_XWOBA,
) -> List[Dict[str, Any]]:
    """
    Computes 13-zone xwOBA entries with empirical-Bayes shrinkage.

    Zones with fewer than ``min_zone_bip`` valid xwOBA samples return the
    league baseline and are flagged ``source: fallback`` with a proportional
    confidence. Explicit 0.0 values are preserved.
    """
    if df is None or len(df) == 0:
        rows = pd.DataFrame(columns=["zone_name", "xwoba"])
    else:
        zone_names = zone_names_for_rows(df, default_bats=bats)
        xwoba_vals = _extract_xwoba_series(df)
        rows = pd.DataFrame(
            {"zone_name": zone_names.to_numpy(), "xwoba": xwoba_vals.to_numpy()},
            index=df.index,
        )

    xwoba_series = (
        pd.to_numeric(rows["xwoba"], errors="coerce")
        if len(rows)
        else pd.Series(dtype=float)
    )
    valid_mask = (
        xwoba_series.notna() & np.isfinite(xwoba_series)
        if len(rows)
        else pd.Series(dtype=bool)
    )

    entries: List[Dict[str, Any]] = []
    for zone in ZONE_NAMES:
        if len(rows):
            z_mask = (rows["zone_name"] == zone) & valid_mask
            z_values = xwoba_series[z_mask]
        else:
            z_values = pd.Series(dtype=float)

        sample_count = int(len(z_values))
        observed_xwoba = float(z_values.mean()) if sample_count > 0 else 0.0
        observed_xwoba = max(0.0, min(2.0, observed_xwoba))

        confidence = (
            min(1.0, sample_count / float(min_zone_bip)) if min_zone_bip > 0 else 1.0
        )
        if sample_count >= min_zone_bip and sample_count > 0:
            denom = float(sample_count + shrink_k)
            shrunk = (
                (sample_count * observed_xwoba + shrink_k * league_avg_xwoba) / denom
                if denom > 0
                else observed_xwoba
            )
            source = "statcast"
        else:
            shrunk = float(league_avg_xwoba)
            source = "fallback"

        shrunk = round(max(0.0, min(2.0, shrunk)), 3)
        label = _zone_label(shrunk, league_avg_xwoba)
        entries.append(
            {
                "zone": zone,
                "name": zone,
                "xwoba": shrunk,
                "label": label,
                "color": _zone_color(label),
                "sample_size": sample_count,
                "observed_xwoba": round(observed_xwoba, 3),
                "confidence": round(confidence, 3),
                "source": source,
            }
        )
    return entries


# ─── League baselines ────────────────────────────────────────────────────────

def league_baselines(df: pd.DataFrame) -> Dict[str, Any]:
    """Computes empirical league-wide baselines from a canonical frame."""
    pa = pa_summary(df)
    pitch = pitch_metrics(df)
    batted_ball = batted_ball_distributions(df)
    command = command_summary(df)

    pitch_types: Dict[str, Any] = {}
    command_by_pitch_type: Dict[str, Any] = {}
    if df is not None and len(df) > 0 and "pitch_type" in df.columns:
        total = len(df)
        for code, group in df.groupby("pitch_type", dropna=True):
            code_str = str(code).strip().upper()
            if not code_str:
                continue
            first = group.iloc[0]
            metrics = pitch_metrics(group)
            velocity = pd.to_numeric(group.get("release_speed"), errors="coerce")
            spin = pd.to_numeric(group.get("release_spin_rate"), errors="coerce")
            hb = pd.to_numeric(group.get("horizontal_break_in"), errors="coerce")
            ivb = pd.to_numeric(group.get("induced_vertical_break_in"), errors="coerce")
            cmd = command_summary(group)
            command_by_pitch_type[code_str] = cmd
            pitch_types[code_str] = {
                "code": code_str,
                "id": str(first.get("pitch_id") or code_str),
                "name": str(first.get("pitch_name") or code_str),
                "category": str(first.get("pitch_category") or ""),
                "pitch_count": int(len(group)),
                "usage_pct": round(len(group) / float(total), 4),
                "velocity": {
                    "mean": round(float(velocity.mean()), 2) if velocity.notna().any() else 0.0,
                    "p10": _perc(velocity, 10),
                    "p50": _perc(velocity, 50),
                    "p90": _perc(velocity, 90),
                },
                "spin_rate": {
                    "mean": round(float(spin.mean()), 1) if spin.notna().any() else 0.0,
                    "p50": _perc(spin, 50),
                },
                "horizontal_break_in": round(float(hb.mean()), 2) if hb.notna().any() else 0.0,
                "induced_vertical_break_in": round(float(ivb.mean()), 2) if ivb.notna().any() else 0.0,
                "spin_axis_deg": circular_mean_deg(group.get("spin_axis", [])),
                "whiff_pct": metrics["whiff_pct"],
                "chase_pct": metrics["chase_pct"],
                "zone_pct": metrics["zone_pct"],
                "gb_pct": metrics["gb_pct"],
                "command": cmd,
            }

    by_platoon: Dict[str, Any] = {}
    by_count: Dict[str, Any] = {}
    if df is not None and len(df) > 0:
        if "stand" in df.columns and "p_throws" in df.columns:
            valid_hand = df["stand"].isin(["L", "R"]) & df["p_throws"].isin(["L", "R"])
            for (stand, throws), group in df.loc[valid_hand].groupby(["stand", "p_throws"]):
                by_platoon[f"{stand}_vs_{throws}"] = pitch_metrics(group)
        if "balls" in df.columns and "strikes" in df.columns:
            counts = pd.to_numeric(df["balls"], errors="coerce") * 10 + pd.to_numeric(
                df["strikes"], errors="coerce"
            )
            valid_count = counts.notna() & (counts >= 0) & (counts <= 32)
            count_frame = df.loc[valid_count].copy()
            for code, group in count_frame.groupby(counts[valid_count].astype(int)):
                balls_val = code // 10
                strikes_val = code % 10
                if balls_val <= 3 and strikes_val <= 2:
                    by_count[f"{balls_val}-{strikes_val}"] = pitch_metrics(group)

    return {
        "row_count": int(len(df)) if df is not None else 0,
        "pa": pa,
        "pitch": pitch,
        "batted_ball": batted_ball,
        "command": command,
        "pitch_types": dict(sorted(pitch_types.items())),
        "command_by_pitch_type": dict(sorted(command_by_pitch_type.items())),
        "by_platoon": dict(sorted(by_platoon.items())),
        "by_count": dict(sorted(by_count.items())),
    }
