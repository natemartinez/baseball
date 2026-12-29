"""
Integration tests for Infield Throws, Batter-Runner Timing, and Contact Outcome Telemetry.
"""

import pytest
from backend.engine.batting_engine.contact.contact_outcome import resolve_contact_outcome
from backend.engine.game_engine.fielding_logic import ActiveDefense


def test_routine_groundout_to_ss_has_throw_telemetry():
    # 90 mph grounder at 0 deg launch, -15 spray to SS
    res = resolve_contact_outcome(90.0, 0.0, -15.0, batter_speed=65.0)
    assert res is not None
    assert res["call"] == "IN_PLAY_OUT"
    batted = res["batted_ball"]
    assert "throw" in batted
    throw_data = batted["throw"]
    assert throw_data is not None
    assert throw_data["thrower_id"] == "SS"
    assert throw_data["target_base"] == "1B"
    assert throw_data["is_out"] is True
    throws = batted["throws"]
    assert len(throws) == 1
    assert len(throws[0]["samples"]) >= 2
    assert throws[0]["samples"][0][3] == pytest.approx(throws[0]["throw_start_time_s"], abs=0.02)
    assert throws[0]["samples"][-1][3] == pytest.approx(throws[0]["ball_arrival_time_s"], abs=0.02)
    assert throw_data["ball_arrival_time_s"] < throw_data["runner_arrival_time_s"]


def test_deep_chopper_with_elite_runner_becomes_infield_single():
    # Slow chopper in SS hole: 48 mph, 2 deg launch, -17 spray
    # With elite batter speed 98, runner beats throw; with speed 65, runner is out
    res_out = resolve_contact_outcome(48.0, 2.0, -17.0, batter_speed=65.0)
    assert res_out["call"] == "IN_PLAY_OUT"
    assert res_out["batted_ball"]["throw"]["is_out"] is True

    res_single = resolve_contact_outcome(48.0, 2.0, -17.0, batter_speed=98.0)
    assert res_single["call"] == "SINGLE"
    assert "Infield single" in res_single["description"] or "beats the throw" in res_single["description"]
    batted = res_single["batted_ball"]
    assert "throw" in batted
    assert batted["throw"] is not None
    assert batted["throw"]["is_out"] is False
    assert batted["throw"]["runner_arrival_time_s"] < batted["throw"]["ball_arrival_time_s"]


def test_airborne_flyout_generates_throw_in_timeline_and_settle():
    # 95 mph fly ball caught airborne by CF; legacy throw stays None for caught flies,
    # while the additive throws timeline records the outfielder's throw-in.
    res = resolve_contact_outcome(95.0, 30.0, 0.0, batter_speed=70.0)
    assert res is not None
    assert res["call"] == "IN_PLAY_OUT"
    assert res["batted_ball"]["throw"] is None
    throws = res["batted_ball"]["throws"]
    assert isinstance(throws, list) and throws
    assert throws[0]["receiver_id"] in ("3B", "SS", "2B", "1B", "C", "P")
    assert res["batted_ball"]["play_end_time_s"] > res["batted_ball"]["hang_time_s"]
