"""
Canonical Statcast schema definitions and validation.

This module owns the contract between raw Baseball Savant rows (the columns
returned by ``pybaseball.statcast`` / the Savant CSV export) and the normalized
canonical DataFrame consumed by the profile builder and calibration validator.

Contracts:
- Raw Savant movement (``pfx_x`` / ``pfx_z``) is in feet and uses the
  catcher/center-field sign convention (positive x = catcher's right / +X).
- Canonical ``pfx_x`` / ``pfx_z`` are in inches using that same world sign
  convention. Engine-convention movement lives in ``horizontal_break_in``
  (positive = pitcher's glove side, so LHP is mirrored) and
  ``induced_vertical_break_in`` (positive = ride, negative = drop).
- Savant ``pfx_z`` is already gravity-removed (it is induced vertical break),
  so no additional gravity subtraction is applied during normalization.
"""

from typing import Any, Dict, Iterable, Sequence

import pandas as pd

SCHEMA_VERSION = "statcast-raw-v1"
PROFILE_SCHEMA_VERSION = "statcast-profiles-v1"
CALIBRATION_SCHEMA_VERSION = "statcast-calibration-v1"

# Columns that must exist on every raw Savant chunk. A missing required column
# is a hard schema failure (not silently filled) so feed changes are visible.
RAW_REQUIRED_COLUMNS: Sequence[str] = (
    "game_date",
    "pitcher",
    "batter",
    "pitch_type",
    "release_speed",
    "plate_x",
    "plate_z",
    "pfx_x",
    "pfx_z",
    "zone",
    "description",
    "stand",
    "p_throws",
    "balls",
    "strikes",
)

# Optional raw columns carried through normalization when present. Missing
# optional columns are created as NaN/False on the canonical frame.
RAW_OPTIONAL_COLUMNS: Sequence[str] = (
    "game_pk",
    "at_bat_number",
    "pitch_number",
    "player_name",
    "game_year",
    "inning",
    "inning_topbot",
    "outs_when_up",
    "on_1b",
    "on_2b",
    "on_3b",
    "home_team",
    "away_team",
    "type",
    "bb_type",
    "events",
    "release_pos_x",
    "release_pos_y",
    "release_pos_z",
    "release_extension",
    "effective_speed",
    "release_spin_rate",
    "spin_axis",
    "launch_speed",
    "launch_angle",
    "hc_x",
    "hc_y",
    "hit_distance_sc",
    "delta_run_exp",
    "estimated_woba_using_speedangle",
    "woba_value",
    "sz_top",
    "sz_bot",
)

# Canonical columns produced by scripts/statcast/normalize.py.
CANONICAL_COLUMNS: Sequence[str] = (
    # Identifiers / time
    "game_pk",
    "at_bat_number",
    "pitch_number",
    "game_date",
    # Game context
    "balls",
    "strikes",
    "outs",
    "inning",
    "inning_topbot",
    "on_1b",
    "on_2b",
    "on_3b",
    "home_team",
    "away_team",
    # Participants / handedness
    "pitcher",
    "player_name",
    "batter",
    "stand",
    "p_throws",
    # Pitch identity
    "pitch_type",
    "pitch_id",
    "pitch_name",
    "pitch_category",
    # Release / shape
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
    "horizontal_break_in",
    "induced_vertical_break_in",
    # Plate location / zone
    "plate_x",
    "plate_z",
    "sz_top",
    "sz_bot",
    "zone",
    # Outcome / batted ball
    "description",
    "events",
    "type",
    "bb_type",
    "launch_speed",
    "launch_angle",
    "hc_x",
    "hc_y",
    "hit_distance_sc",
    "delta_run_exp",
    "xwoba",
)

# Hard physical bounds used to reject corrupt rows / sanitize optional fields.
RAW_BOUNDS: Dict[str, tuple] = {
    "release_speed": (40.0, 110.0),
    "release_spin_rate": (0.0, 4500.0),
    "spin_axis": (0.0, 360.0),
    "release_pos_x": (-15.0, 15.0),
    "release_pos_y": (30.0, 80.0),
    "release_pos_z": (2.0, 12.0),
    "release_extension": (3.0, 10.0),
    "pfx_x": (-3.0, 3.0),
    "pfx_z": (-3.0, 3.0),
    "plate_x": (-5.0, 5.0),
    "plate_z": (-2.0, 10.0),
    "sz_top": (2.0, 5.0),
    "sz_bot": (1.0, 2.5),
    "launch_speed": (30.0, 125.0),
    "launch_angle": (-90.0, 90.0),
    "hc_x": (-100.0, 400.0),
    "hc_y": (-100.0, 400.0),
    "hit_distance_sc": (0.0, 600.0),
    "delta_run_exp": (-10.0, 10.0),
    "xwoba": (0.0, 2.0),
}


class SchemaError(ValueError):
    """Raised when a Statcast frame violates the expected schema."""


def ensure_frame(frame: Any) -> pd.DataFrame:
    """Coerces a DataFrame or sequence of row dicts into a DataFrame."""
    if isinstance(frame, pd.DataFrame):
        return frame
    if isinstance(frame, Iterable):
        return pd.DataFrame(list(frame))
    raise SchemaError(f"Unsupported frame type: {type(frame).__name__}")


def _non_null_count(series: pd.Series) -> int:
    return int(series.notna().sum())


def validate_raw_columns(frame: Any) -> pd.DataFrame:
    """Verifies every required raw column is present, returning the frame."""
    df = ensure_frame(frame)
    missing = [col for col in RAW_REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise SchemaError(
            "Missing required Statcast columns: " + ", ".join(missing)
        )
    return df


def validate_raw_frame(frame: Any, allow_empty: bool = False) -> pd.DataFrame:
    """
    Validates a raw Savant chunk before caching/normalizing.

    Rejects missing required columns, empty frames, and malformed responses
    where required fields are entirely unusable (e.g. all-NaN velocity).
    """
    df = validate_raw_columns(frame)
    if df.empty and not allow_empty:
        raise SchemaError("Statcast frame is empty")
    if df.empty:
        return df

    for col in ("game_date", "pitcher", "batter", "pitch_type", "p_throws", "stand"):
        if _non_null_count(df[col]) == 0:
            raise SchemaError(f"Required column '{col}' has no usable values")

    numeric_required = (
        "release_speed",
        "plate_x",
        "plate_z",
        "pfx_x",
        "pfx_z",
        "balls",
        "strikes",
    )
    for col in numeric_required:
        numeric = pd.to_numeric(df[col], errors="coerce")
        if _non_null_count(numeric) == 0:
            raise SchemaError(f"Required numeric column '{col}' is not parseable")

    dates = pd.to_datetime(df["game_date"], errors="coerce", format="mixed")
    if _non_null_count(dates) == 0:
        raise SchemaError("Required column 'game_date' contains no parseable dates")

    return df


def validate_canonical_frame(frame: Any, allow_empty: bool = False) -> pd.DataFrame:
    """Verifies the normalized canonical frame contains every contract column."""
    df = ensure_frame(frame)
    missing = [col for col in CANONICAL_COLUMNS if col not in df.columns]
    if missing:
        raise SchemaError(
            "Canonical frame missing columns: " + ", ".join(missing)
        )
    if df.empty and not allow_empty:
        raise SchemaError("Canonical frame is empty")
    if not df.empty:
        for col in (
            "pitcher",
            "batter",
            "game_date",
            "pitch_id",
            "pitch_type",
            "p_throws",
            "stand",
            "release_speed",
            "plate_x",
            "plate_z",
            "pfx_x",
            "pfx_z",
        ):
            if _non_null_count(df[col]) == 0:
                raise SchemaError(f"Canonical column '{col}' has no usable values")
    return df


def schema_metadata() -> Dict[str, Any]:
    """Returns provenance-friendly schema metadata for manifests/artifacts."""
    return {
        "schema_version": SCHEMA_VERSION,
        "required_columns": list(RAW_REQUIRED_COLUMNS),
        "optional_columns": list(RAW_OPTIONAL_COLUMNS),
        "canonical_columns": list(CANONICAL_COLUMNS),
        "movement_units": {"raw": "feet", "canonical": "inches"},
    }
