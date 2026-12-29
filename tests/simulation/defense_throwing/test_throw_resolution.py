"""Target functionality tests for relay/cutoff throws, throw errors, and DP pivots."""

import pytest

from backend.engine.game_engine.fielding_logic import ActiveDefense
from backend.engine.game_engine.physics.fielder_throw import (
    evaluate_throw_accuracy,
    solve_double_play_pivot,
    solve_fielder_throw,
    solve_relay_throw,
)


def test_relay_throw_uses_cutoff_on_long_outfield_throw():
    defense = ActiveDefense.default()
    deep = solve_relay_throw(
        "LF", -100.0, 300.0, 3.0, 1.0, "HOME", defense=defense
    )
    assert deep.is_relay is True
    assert deep.target_base.upper() == "HOME"
    assert deep.cutoff_fielder_id in ("1B", "2B", "3B", "SS")
    assert len(deep.segments) == 2
    assert deep.ball_arrival_time_s > deep.segments[0].ball_arrival_time_s
    assert deep.is_error is False

    shallow = solve_relay_throw(
        "LF", -100.0, 260.0, 3.0, 1.0, "2B", defense=defense
    )
    assert shallow.is_relay is False
    assert shallow.cutoff_fielder_id is None
    assert len(shallow.segments) == 1


def test_throw_accuracy_flags_offline_throw():
    low = solve_fielder_throw(
        "SS",
        -45.0,
        115.0,
        0.0,
        1.0,
        arm_strength=80.0,
        arm_accuracy=10.0,
        transfer_speed=65.0,
        body_control=30.0,
        target_base="1B",
    )
    high = solve_fielder_throw(
        "SS",
        -45.0,
        115.0,
        0.0,
        1.0,
        arm_strength=80.0,
        arm_accuracy=95.0,
        transfer_speed=65.0,
        body_control=90.0,
        target_base="1B",
    )
    low_eval = evaluate_throw_accuracy(low, receiver_catch_radius_ft=2.0, rng=None)
    high_eval = evaluate_throw_accuracy(high, receiver_catch_radius_ft=2.0, rng=None)
    assert low_eval.is_error is True
    assert low_eval.error_type
    assert high_eval.is_error is False
    assert low.offline_distance_ft > high.offline_distance_ft


def test_double_play_pivot_relay_timing():
    defense = ActiveDefense.default()
    first = solve_fielder_throw(
        "SS",
        -45.0,
        115.0,
        0.0,
        1.0,
        arm_strength=75.0,
        arm_accuracy=85.0,
        transfer_speed=75.0,
        body_control=75.0,
        target_base="2B",
    )
    dp = solve_double_play_pivot(first, defense=defense)
    assert dp.is_relay is True
    assert dp.target_base == "1B"
    assert dp.cutoff_fielder_id == "2B"
    assert len(dp.segments) == 2
    assert dp.segments[0].target_base == "2B"
    assert dp.segments[-1].target_base == "1B"
    assert dp.ball_arrival_time_s > first.ball_arrival_time_s
