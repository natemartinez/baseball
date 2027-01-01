"""
Statcast normalization: raw Savant rows -> canonical pitch-level frame.

Key unit/sign contracts (validated by tests/data_pipeline/test_normalize.py):
- Raw ``pfx_x`` / ``pfx_z`` are in feet; canonical ``pfx_x`` / ``pfx_z`` are
  converted to inches.
- Savant ``pfx_x`` is in world/catcher coordinates (positive = catcher's right,
  the engine's +X). Engine ``horizontal_break_in`` is glove-side positive, so
  LHP movement is mirrored: ``hb = -pfx_x_in`` for LHP, ``hb = +pfx_x_in`` for RHP.
  This is the exact inverse of ``Bat.build_pitch_path`` (bat.py).
- Savant ``pfx_z`` is already induced (gravity removed) vertical break, so
  ``induced_vertical_break_in = pfx_z * 12``. No extra gravity subtraction is
  applied; ``induced_vertical_break_inches`` exposes an optional adjustment for
  alternate raw feeds.
- Savant zone numbers are preserved in ``zone`` (1-9 in-zone, 11-14 out of zone)
  and interpreted relative to batter handedness later in features.py.
"""

from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .schema import (
    CANONICAL_COLUMNS,
    RAW_BOUNDS,
    RAW_OPTIONAL_COLUMNS,
    RAW_REQUIRED_COLUMNS,
    SchemaError,
    ensure_frame,
    validate_raw_columns,
)

# Savant pitch code -> engine pitch identity.
# Categories match the seed fixture vocabulary (uppercase) used by the engine.
PITCH_TYPE_MAP: Dict[str, Dict[str, str]] = {
    "FF": {"id": "4SFB", "name": "4-Seam Fastball", "category": "FASTBALL"},
    "FA": {"id": "4SFB", "name": "4-Seam Fastball", "category": "FASTBALL"},
    "SI": {"id": "SI", "name": "Sinker", "category": "FASTBALL"},
    "FT": {"id": "SI", "name": "Sinker", "category": "FASTBALL"},
    "FC": {"id": "FC", "name": "Cutter", "category": "FASTBALL"},
    "SL": {"id": "SL", "name": "Slider", "category": "BREAKING"},
    "ST": {"id": "ST", "name": "Sweeper", "category": "BREAKING"},
    "SV": {"id": "SV", "name": "Slurve", "category": "BREAKING"},
    "CU": {"id": "CU", "name": "Curveball", "category": "BREAKING"},
    "KC": {"id": "KC", "name": "Knuckle Curve", "category": "BREAKING"},
    "CS": {"id": "CS", "name": "Slow Curve", "category": "BREAKING"},
    "CH": {"id": "CH", "name": "Changeup", "category": "OFFSPEED"},
    "FS": {"id": "FS", "name": "Splitter", "category": "OFFSPEED"},
    "FO": {"id": "FS", "name": "Splitter", "category": "OFFSPEED"},
    "KN": {"id": "KN", "name": "Knuckleball", "category": "OFFSPEED"},
    "EP": {"id": "EP", "name": "Eephus", "category": "OFFSPEED"},
    "SC": {"id": "SC", "name": "Screwball", "category": "OFFSPEED"},
    "PO": {"id": "PO", "name": "Pitchout", "category": "OTHER"},
    "IN": {"id": "IN", "name": "Intentional Ball", "category": "OTHER"},
    "UN": {"id": "UN", "name": "Unknown", "category": "OTHER"},
}

CRITICAL_BOUND_FIELDS = ("release_speed", "pfx_x", "pfx_z", "plate_x", "plate_z")

NUMERIC_COLUMNS = (
    "game_pk",
    "at_bat_number",
    "pitch_number",
    "balls",
    "strikes",
    "outs",
    "inning",
    "pitcher",
    "batter",
    "release_speed",
    "release_pos_x",
    "release_pos_y",
    "release_pos_z",
    "release_extension",
    "release_spin_rate",
    "spin_axis",
    "effective_speed",
    "pfx_x",
    "pfx_z",
    "plate_x",
    "plate_z",
    "sz_top",
    "sz_bot",
    "zone",
    "launch_speed",
    "launch_angle",
    "hc_x",
    "hc_y",
    "hit_distance_sc",
    "delta_run_exp",
    "estimated_woba_using_speedangle",
    "woba_value",
)

INTEGER_COLUMNS = (
    "game_pk",
    "at_bat_number",
    "pitch_number",
    "balls",
    "strikes",
    "outs",
    "inning",
    "pitcher",
    "batter",
    "zone",
)

STRING_COLUMNS = (
    "game_date",
    "inning_topbot",
    "home_team",
    "away_team",
    "player_name",
    "stand",
    "p_throws",
    "pitch_type",
    "description",
    "events",
    "type",
    "bb_type",
)


class PitchTypeError(SchemaError):
    """Raised when a raw Savant pitch code has no engine mapping."""


def map_pitch_type(code: Any) -> Dict[str, str]:
    """Maps a Savant pitch code to canonical engine id/name/category."""
    if code is None or (isinstance(code, float) and np.isnan(code)):
        raise PitchTypeError("Pitch type code is missing")
    clean = str(code).strip().upper()
    mapped = PITCH_TYPE_MAP.get(clean)
    if mapped is None:
        raise PitchTypeError(f"Unknown Savant pitch type code: '{code}'")
    return dict(mapped, code=clean)


def ft_to_inches(value: float) -> float:
    """Converts feet to inches."""
    return float(value) * 12.0


def induced_vertical_break_inches(
    pfx_z_ft: float, gravity_adjustment_in: float = 0.0
) -> float:
    """
    Converts Savant pfx_z (feet) to induced vertical break (inches).

    Savant pfx_z is already measured relative to a gravity-only trajectory, so
    ``gravity_adjustment_in`` should stay 0 for Savant feeds. Alternate feeds
    that report raw vertical separation can pass an explicit gravity term.
    """
    return ft_to_inches(pfx_z_ft) + float(gravity_adjustment_in)


def movement_to_engine(
    pfx_x_ft: float,
    pfx_z_ft: float,
    p_throws: str,
    gravity_adjustment_in: float = 0.0,
) -> Tuple[float, float]:
    """
    Converts Savant movement (ft) to engine (HB, IVB) in inches.

    Engine HB is glove-side positive: RHP uses +pfx_x, LHP is mirrored.
    Engine IVB is positive for ride, negative for drop.
    """
    hand = str(p_throws or "").strip().upper()
    if hand not in ("L", "R"):
        raise SchemaError(f"Invalid pitcher handedness: '{p_throws}'")
    pfx_x_in = ft_to_inches(pfx_x_ft)
    hb_in = -pfx_x_in if hand == "L" else pfx_x_in
    ivb_in = induced_vertical_break_inches(pfx_z_ft, gravity_adjustment_in)
    return hb_in, ivb_in


def _coerce_string(series: pd.Series) -> pd.Series:
    cleaned = series.astype("string").str.strip()
    cleaned = cleaned.mask(cleaned == "", pd.NA)
    return cleaned.astype(object).where(cleaned.notna(), np.nan)


def _apply_bounds(
    df: pd.DataFrame, fields: Tuple[str, ...], report: Dict[str, Any]
) -> pd.Series:
    """Masks out-of-range values to NaN, returning a boolean keep mask."""
    keep = pd.Series(True, index=df.index)
    for field in fields:
        if field not in RAW_BOUNDS or field not in df.columns:
            continue
        low, high = RAW_BOUNDS[field]
        values = df[field]
        invalid = values.notna() & ((values < low) | (values > high))
        count = int(invalid.sum())
        if count:
            report["sanitized_values"][field] = (
                report["sanitized_values"].get(field, 0) + count
            )
            if field in CRITICAL_BOUND_FIELDS:
                keep &= ~invalid
            else:
                df.loc[invalid, field] = np.nan
    return keep


def normalize_statcast_with_report(
    frame: Any,
    *,
    validate_schema: bool = True,
    drop_unknown_pitch_types: bool = False,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Normalizes raw Savant rows into the canonical schema.

    Returns (canonical_df, report). Rows missing critical values or carrying
    physically impossible critical values are dropped and counted in the report.
    Unknown pitch codes raise ``PitchTypeError`` unless
    ``drop_unknown_pitch_types`` is True (then those rows are dropped/counted).
    """
    if validate_schema:
        raw = validate_raw_columns(frame)
    else:
        raw = ensure_frame(frame)

    missing_required = [c for c in RAW_REQUIRED_COLUMNS if c not in raw.columns]
    if missing_required:
        raise SchemaError(
            "Missing required Statcast columns: " + ", ".join(missing_required)
        )

    df = raw.copy()
    report: Dict[str, Any] = {
        "input_rows": int(len(df)),
        "dropped": {},
        "sanitized_values": {},
        "unknown_pitch_types": {},
    }

    # Ensure every optional column exists before coercion.
    for col in RAW_OPTIONAL_COLUMNS:
        if col not in df.columns:
            if col in ("on_1b", "on_2b", "on_3b"):
                df[col] = False
            else:
                df[col] = np.nan
    # Savant exposes outs as outs_when_up; canonical name is outs.
    if "outs_when_up" in df.columns:
        df["outs"] = df["outs_when_up"]
    elif "outs" not in df.columns:
        df["outs"] = np.nan

    # Dates
    parsed_dates = pd.to_datetime(df["game_date"], errors="coerce", format="mixed")
    df["game_date"] = parsed_dates.dt.strftime("%Y-%m-%d")

    # Strings + handedness normalization.
    for col in STRING_COLUMNS:
        if col != "game_date":
            df[col] = _coerce_string(df[col])
    if "pitch_type" in df.columns:
        df["pitch_type"] = df["pitch_type"].map(
            lambda v: v.strip().upper() if isinstance(v, str) else np.nan
        )
    for col in ("p_throws", "stand"):
        df[col] = df[col].map(
            lambda v: v.strip().upper() if isinstance(v, str) else np.nan
        )

    # Runner presence booleans (Savant runner columns hold runner ids or NaN).
    for col in ("on_1b", "on_2b", "on_3b"):
        df[col] = df[col].notna() & (df[col].astype(str).str.strip() != "")

    # Numeric coercion.
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    est_xwoba = df["estimated_woba_using_speedangle"]
    woba_val = df["woba_value"]
    df["xwoba"] = est_xwoba.where(est_xwoba.notna(), woba_val).astype(float)

    # Validate critical values.
    before = len(df)
    critical_mask = pd.Series(True, index=df.index)
    critical_mask &= parsed_dates.notna()
    for col in ("pitcher", "batter", "release_speed", "plate_x", "plate_z", "pfx_x", "pfx_z"):
        critical_mask &= df[col].notna()
    critical_mask &= df["pitch_type"].notna()
    critical_mask &= df["p_throws"].isin(["L", "R"])
    critical_mask &= df["stand"].isin(["L", "R"])
    keep_mask = _apply_bounds(df, CRITICAL_BOUND_FIELDS, report)
    final_keep = critical_mask & keep_mask
    dropped_invalid = int((~final_keep).sum())
    if dropped_invalid:
        report["dropped"]["invalid_critical"] = dropped_invalid
        df = df.loc[final_keep].copy()
        parsed_dates = parsed_dates.loc[final_keep]

    # Pitch type mapping.
    if not df.empty:
        mapped_records = []
        unknown_codes = set()
        for code in df["pitch_type"].tolist():
            try:
                mapped_records.append(map_pitch_type(code))
            except PitchTypeError:
                unknown_codes.add(str(code))
                mapped_records.append(None)
        if unknown_codes:
            if not drop_unknown_pitch_types:
                raise PitchTypeError(
                    "Unknown Savant pitch type code(s): "
                    + ", ".join(sorted(unknown_codes))
                )
            map_keep = pd.Series(
                [item is not None for item in mapped_records], index=df.index
            )
            report["unknown_pitch_types"] = {
                code: int((df["pitch_type"] == code).sum())
                for code in sorted(unknown_codes)
            }
            report["dropped"]["unknown_pitch_type"] = int((~map_keep).sum())
            df = df.loc[map_keep].copy()
            mapped_records = [item for item in mapped_records if item is not None]

        if not df.empty:
            df["pitch_id"] = [item["id"] for item in mapped_records]
            df["pitch_name"] = [item["name"] for item in mapped_records]
            df["pitch_category"] = [item["category"] for item in mapped_records]

            # Movement: feet -> inches; LHP mirror for engine HB.
            df["pfx_x"] = df["pfx_x"] * 12.0
            df["pfx_z"] = df["pfx_z"] * 12.0
            sign = np.where(df["p_throws"].to_numpy() == "L", -1.0, 1.0)
            df["horizontal_break_in"] = df["pfx_x"].to_numpy() * sign
            df["induced_vertical_break_in"] = df["pfx_z"].to_numpy()

    # Sanitize non-critical bounds to NaN (movement/plate fields are already
    # converted or validated above, so only apply raw-unit bounds to them).
    sanitize_fields = tuple(
        field
        for field in RAW_BOUNDS
        if field not in ("pfx_x", "pfx_z", "release_speed", "plate_x", "plate_z")
    )
    _apply_bounds(df, sanitize_fields, report)

    # Fill defaults for missing optional context values where useful.
    if "outs" not in df.columns:
        df["outs"] = np.nan
    for col in ("sz_top", "sz_bot"):
        if col in df.columns:
            df[col] = df[col].where(df[col].notna(), np.nan)

    # Integer-ish columns (nullable Int64).
    for col in INTEGER_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").round().astype("Int64")

    # Remove original raw column names not in canonical; canonical order.
    for col in CANONICAL_COLUMNS:
        if col not in df.columns:
            df[col] = np.nan
    df = df.loc[:, list(CANONICAL_COLUMNS)].copy()

    # Nullable string columns remain object/NaN; keep booleans for runners.
    report["output_rows"] = int(len(df))
    report["dropped"]["total"] = int(before - len(df))
    df.attrs["normalize_report"] = report
    return df, report


def normalize_statcast(
    frame: Any,
    *,
    validate_schema: bool = True,
    drop_unknown_pitch_types: bool = False,
) -> pd.DataFrame:
    """Normalizes raw Savant rows into the canonical schema (DataFrame only)."""
    df, _ = normalize_statcast_with_report(
        frame,
        validate_schema=validate_schema,
        drop_unknown_pitch_types=drop_unknown_pitch_types,
    )
    return df
