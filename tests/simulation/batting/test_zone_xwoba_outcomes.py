"""Unit tests for direct zone_xwoba consumers in Bat and BatterStrategy."""

import pytest

from backend.engine.ai.batting.swing_decision import BatterStrategy, MODEL_CONFIG
from backend.engine.ai.batting.swing_decision.strategy import _hot_cold_factor
from backend.engine.batting_engine.bat import Bat, BatSpec, SwingInput
from backend.engine.batting_engine.batter_info.batters import (
    BatterInstanceManager,
    InGameBatterRatings,
)


def _ratings(zone_xwoba=None) -> InGameBatterRatings:
    return BatterInstanceManager.get_adjusted_ratings(
        {
            "id": 1,
            "name": "Zone Outcome Batter",
            "handedness": "R",
            "ratings": {"power": 70.0, "contact": 70.0, "vision": 70.0, "speed": 60.0},
            "zone_xwoba": zone_xwoba or {},
        },
        pitcher_hand="R",
    )


def _heart_delivery():
    return {
        "selected_pitch": "4-Seam Fastball",
        "pitch_category": "Fastball",
        "velocity_mph": 93.0,
        "release_speed_mph": 93.0,
        "horizontal_break_in": 0.0,
        "induced_vertical_break_in": 10.0,
        "realized_x": 0.0,
        "realized_z": 2.5,
        "realized_zone_cat": "HEART",
        "is_strike": True,
        "pitch_effectiveness": 80.0,
    }


def test_bat_zone_xwoba_scales_exit_velocity_and_preserves_zero():
    delivery = _heart_delivery()
    swing = SwingInput(aim_x=0.0, aim_y=2.5, timing_offset_ms=0.0, charge=0.6)

    hot_bat = Bat.from_ratings(_ratings({"heart": 0.400}))
    neutral_bat = Bat.from_ratings(_ratings({"heart": 0.315}))
    cold_bat = Bat.from_ratings(_ratings({"heart": 0.230}))
    zero_bat = Bat(BatSpec.from_ratings(_ratings()), zone_xwoba={"heart": 0.0})

    hot_res = hot_bat.resolve_swing(delivery, swing, actual_zone_name="heart")
    neutral_res = neutral_bat.resolve_swing(delivery, swing, actual_zone_name="heart")
    cold_res = cold_bat.resolve_swing(delivery, swing, actual_zone_name="heart")
    zero_res = zero_bat.resolve_swing(delivery, swing, actual_zone_name="heart")

    assert hot_res.contacted and neutral_res.contacted and cold_res.contacted and zero_res.contacted
    assert hot_res.exit_velocity_mph > neutral_res.exit_velocity_mph
    assert neutral_res.exit_velocity_mph > cold_res.exit_velocity_mph
    assert cold_res.exit_velocity_mph > zero_res.exit_velocity_mph


def test_swing_model_config_hot_cold_centered_on_xwoba():
    assert MODEL_CONFIG["hot_cold"] == {
        "center": 0.315,
        "scale": 0.08,
        "clamp": 1.0,
        "strike": 0.25,
        "ball": 0.1,
    }


def test_hot_cold_factor_uses_xwoba_center_and_preserves_zero():
    neutral_factor = _hot_cold_factor({"heart": 0.315}, "heart", True, MODEL_CONFIG)
    hot_factor = _hot_cold_factor({"heart": 0.400}, "heart", True, MODEL_CONFIG)
    cold_factor = _hot_cold_factor({"heart": 0.230}, "heart", True, MODEL_CONFIG)
    zero_factor = _hot_cold_factor({"heart": 0.0}, "heart", True, MODEL_CONFIG)
    missing_factor = _hot_cold_factor({}, "heart", True, MODEL_CONFIG)

    assert neutral_factor == pytest.approx(0.0)
    assert missing_factor == pytest.approx(0.0)
    assert hot_factor > 0.0
    assert cold_factor < 0.0
    assert zero_factor == pytest.approx(-0.25)


def test_batter_strategy_reads_zone_xwoba():
    delivery = _heart_delivery()
    hot_eval = BatterStrategy(_ratings({"heart": 0.400})).evaluate_swing(
        delivery, actual_zone_name="heart", balls=1, strikes=1
    )
    neutral_eval = BatterStrategy(_ratings({"heart": 0.315})).evaluate_swing(
        delivery, actual_zone_name="heart", balls=1, strikes=1
    )
    cold_eval = BatterStrategy(_ratings({"heart": 0.230})).evaluate_swing(
        delivery, actual_zone_name="heart", balls=1, strikes=1
    )

    assert hot_eval.factors["hot_cold"] > 0.0
    assert neutral_eval.factors["hot_cold"] == pytest.approx(0.0)
    assert cold_eval.factors["hot_cold"] < 0.0
    assert hot_eval.probability > neutral_eval.probability > cold_eval.probability
