"""Normalization unit/sign/NaN/value-handling tests."""

import math

import pandas as pd
import pytest

from scripts.statcast.normalize import (
    PITCH_TYPE_MAP,
    PitchTypeError,
    induced_vertical_break_inches,
    map_pitch_type,
    movement_to_engine,
    normalize_statcast,
    normalize_statcast_with_report,
)
from scripts.statcast.schema import CANONICAL_COLUMNS, SchemaError


def test_fixture_normalizes_without_drops(canonical):
    assert len(canonical) == 31
    assert list(canonical.columns) == list(CANONICAL_COLUMNS)
    report = canonical.attrs["normalize_report"]
    assert report["input_rows"] == 31
    assert report["output_rows"] == 31
    assert report["dropped"]["total"] == 0


def test_dates_are_iso_strings(canonical):
    assert set(canonical["game_date"]) == {"2026-05-01"}


def test_pfx_feet_to_inches_and_rhp_sign(savant_raw, canonical):
    raw_first = savant_raw.iloc[0]
    row = canonical.iloc[0]
    assert raw_first["p_throws"] == "R"
    assert row["pitch_id"] == "4SFB"
    # -0.60 ft -> -7.2 inches in Savant world/catcher coordinates.
    assert math.isclose(row["pfx_x"], -0.60 * 12.0, abs_tol=1e-9)
    assert math.isclose(row["pfx_z"], 1.40 * 12.0, abs_tol=1e-9)
    # RHP engine HB matches Savant pfx_x; IVB matches pfx_z * 12.
    assert math.isclose(row["horizontal_break_in"], row["pfx_x"], abs_tol=1e-9)
    assert math.isclose(row["induced_vertical_break_in"], row["pfx_z"], abs_tol=1e-9)


def test_lhp_movement_mirrors_engine_convention(savant_raw, canonical):
    lhp = canonical[(canonical["p_throws"] == "L") & (canonical["pitch_type"] == "ST")]
    assert len(lhp) > 0
    for _, row in lhp.iterrows():
        assert row["pfx_x"] < 0  # Savant world: LHP sweeper breaks to catcher's left
        assert row["horizontal_break_in"] > 0  # Engine: glove-side positive
        assert math.isclose(row["horizontal_break_in"], -row["pfx_x"], abs_tol=1e-9)


def test_lhp_fastball_mirror(savant_raw, canonical):
    lhp_ff = canonical[(canonical["p_throws"] == "L") & (canonical["pitch_type"] == "FF")]
    assert len(lhp_ff) > 0
    for _, row in lhp_ff.iterrows():
        assert row["pfx_x"] > 0  # LHP arm-side is catcher's right (+X)
        assert row["horizontal_break_in"] < 0
        assert math.isclose(row["horizontal_break_in"], -row["pfx_x"], abs_tol=1e-9)


def test_movement_to_engine_helper():
    hb_r, ivb_r = movement_to_engine(-0.5, 1.25, "R")
    assert math.isclose(hb_r, -6.0)
    assert math.isclose(ivb_r, 15.0)
    hb_l, ivb_l = movement_to_engine(-0.5, 1.25, "L")
    assert math.isclose(hb_l, 6.0)
    assert math.isclose(ivb_l, 15.0)
    with pytest.raises(SchemaError):
        movement_to_engine(0.0, 0.0, "X")


def test_induced_vertical_break_gravity_contract():
    # Savant pfx_z is already gravity-removed: no extra subtraction by default.
    assert induced_vertical_break_inches(1.5) == 18.0
    assert induced_vertical_break_inches(1.5, gravity_adjustment_in=-5.0) == 13.0


def test_pitch_type_mapping_covers_engine_pitch_codes():
    expected = {
        "FF": ("4SFB", "4-Seam Fastball", "FASTBALL"),
        "SI": ("SI", "Sinker", "FASTBALL"),
        "FC": ("FC", "Cutter", "FASTBALL"),
        "SL": ("SL", "Slider", "BREAKING"),
        "ST": ("ST", "Sweeper", "BREAKING"),
        "CU": ("CU", "Curveball", "BREAKING"),
        "KC": ("KC", "Knuckle Curve", "BREAKING"),
        "CH": ("CH", "Changeup", "OFFSPEED"),
        "FS": ("FS", "Splitter", "OFFSPEED"),
        "FO": ("FS", "Splitter", "OFFSPEED"),
        "KN": ("KN", "Knuckleball", "OFFSPEED"),
    }
    for code, (pid, name, category) in expected.items():
        mapped = map_pitch_type(code)
        assert mapped["id"] == pid
        assert mapped["name"] == name
        assert mapped["category"] == category
        assert mapped["code"] == code
    assert "FF" in PITCH_TYPE_MAP
    with pytest.raises(PitchTypeError):
        map_pitch_type("ZZ")
    with pytest.raises(PitchTypeError):
        map_pitch_type(None)


def test_unknown_pitch_type_fails_loudly_or_drops_when_requested(savant_raw):
    frame = savant_raw.copy()
    frame.loc[frame.index[0], "pitch_type"] = "ZZ"
    with pytest.raises(PitchTypeError):
        normalize_statcast(frame)
    canonical, report = normalize_statcast_with_report(frame, drop_unknown_pitch_types=True)
    assert len(canonical) == len(frame) - 1
    assert report["dropped"]["unknown_pitch_type"] == 1
    assert report["unknown_pitch_types"] == {"ZZ": 1}


def test_nan_batted_ball_fields_preserved(canonical):
    whiffs = canonical[canonical["description"].isin(["swinging_strike", "swinging_strike_blocked"])]
    assert len(whiffs) > 0
    assert whiffs["launch_speed"].isna().all()
    assert whiffs["launch_angle"].isna().all()
    assert whiffs["bb_type"].isna().all()


def test_extreme_critical_values_drop_rows_and_report(savant_raw):
    frame = savant_raw.copy()
    frame.loc[frame.index[0], "plate_x"] = 999.0  # critical outlier
    frame.loc[frame.index[1], "release_spin_rate"] = 99999  # non-critical outlier
    canonical, report = normalize_statcast_with_report(frame)
    assert len(canonical) == len(frame) - 1
    assert report["dropped"]["invalid_critical"] == 1
    assert report["sanitized_values"]["release_spin_rate"] == 1
    assert canonical["release_spin_rate"].isna().any() or len(canonical) < len(frame)


def test_invalid_handedness_rows_are_dropped(savant_raw):
    frame = savant_raw.copy()
    frame.loc[frame.index[0], "p_throws"] = "X"
    canonical, report = normalize_statcast_with_report(frame)
    assert len(canonical) == len(frame) - 1
    assert report["dropped"]["invalid_critical"] == 1


def test_runner_columns_become_booleans(savant_raw):
    frame = savant_raw.copy()
    frame["on_1b"] = float("nan")
    frame.loc[frame.index[0], "on_1b"] = 660271
    canonical = normalize_statcast(frame)
    assert canonical.iloc[0]["on_1b"] == True  # noqa: E712
    assert canonical.iloc[1]["on_1b"] == False  # noqa: E712


def test_outs_column_comes_from_outs_when_up(savant_raw, canonical):
    assert "outs" in canonical.columns
    assert canonical["outs"].isna().all()  # fixture has blank outs_when_up
