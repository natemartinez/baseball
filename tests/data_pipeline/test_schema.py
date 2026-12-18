"""Schema validation tests for raw/canonical Statcast frames."""

import pandas as pd
import pytest

from scripts.statcast.schema import (
    CANONICAL_COLUMNS,
    PROFILE_SCHEMA_VERSION,
    RAW_REQUIRED_COLUMNS,
    SCHEMA_VERSION,
    SchemaError,
    schema_metadata,
    validate_canonical_frame,
    validate_raw_columns,
    validate_raw_frame,
)


def test_golden_fixture_passes_raw_validation(savant_raw):
    validated = validate_raw_frame(savant_raw)
    assert len(validated) == 31
    for col in RAW_REQUIRED_COLUMNS:
        assert col in validated.columns
    assert "babip_value" in validated.columns
    assert "hc_x" in validated.columns


def test_missing_required_column_fails(savant_raw):
    broken = savant_raw.drop(columns=["pfx_x"])
    with pytest.raises(SchemaError) as exc:
        validate_raw_frame(broken)
    assert "pfx_x" in str(exc.value)


def test_missing_required_column_detected_by_columns_helper(savant_raw):
    broken = savant_raw.drop(columns=["events"])
    # events is optional in the raw contract; a required column like zone is not.
    assert "events" not in broken.columns
    validate_raw_columns(broken)
    with pytest.raises(SchemaError):
        validate_raw_columns(broken.drop(columns=["zone"]))


def test_empty_frame_rejected():
    empty = pd.DataFrame(columns=list(RAW_REQUIRED_COLUMNS))
    with pytest.raises(SchemaError):
        validate_raw_frame(empty)
    with pytest.raises(SchemaError):
        validate_raw_frame(empty, allow_empty=False)
    assert len(validate_raw_frame(empty, allow_empty=True)) == 0


def test_malformed_numeric_response_rejected(savant_raw):
    broken = savant_raw.copy()
    broken["release_speed"] = "not-a-number"
    with pytest.raises(SchemaError) as exc:
        validate_raw_frame(broken)
    assert "release_speed" in str(exc.value)


def test_malformed_date_response_rejected(savant_raw):
    broken = savant_raw.copy()
    broken["game_date"] = "not-a-date"
    with pytest.raises(SchemaError):
        validate_raw_frame(broken)


def test_canonical_validation(savant_raw):
    from scripts.statcast.normalize import normalize_statcast

    canonical = normalize_statcast(savant_raw)
    validate_canonical_frame(canonical)
    assert list(canonical.columns) == list(CANONICAL_COLUMNS)
    with pytest.raises(SchemaError):
        validate_canonical_frame(canonical.drop(columns=["horizontal_break_in"]))
    with pytest.raises(SchemaError):
        validate_canonical_frame(canonical.iloc[0:0])


def test_schema_metadata():
    meta = schema_metadata()
    assert meta["schema_version"] == SCHEMA_VERSION
    assert meta["movement_units"] == {"raw": "feet", "canonical": "inches"}
    assert "pitch_type" in meta["required_columns"]
    assert PROFILE_SCHEMA_VERSION.startswith("statcast-profiles")
