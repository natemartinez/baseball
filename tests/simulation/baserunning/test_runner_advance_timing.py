"""Target functionality tests for base-to-base and tag-up runner timing."""

import pytest

from backend.engine.game_engine.physics.runner_timing import (
    calculate_base_to_base_time,
    calculate_tag_up_time,
)


def test_base_to_base_timing_scales_with_speed_and_distance():
    elite = calculate_base_to_base_time(speed_rating=95.0, distance_ft=90.0)
    slow = calculate_base_to_base_time(speed_rating=25.0, distance_ft=90.0)
    assert 3.0 <= elite <= 4.0
    assert 3.7 <= slow <= 4.6
    assert elite < slow
    long_leg = calculate_base_to_base_time(speed_rating=95.0, distance_ft=180.0)
    assert long_leg > elite


def test_tag_up_timing_adds_reaction_and_respects_speed():
    fast = calculate_tag_up_time(speed_rating=90.0, distance_ft=90.0)
    slow = calculate_tag_up_time(speed_rating=30.0, distance_ft=90.0)
    base_fast = calculate_base_to_base_time(speed_rating=90.0, distance_ft=90.0)
    assert fast > base_fast
    assert fast < slow
    assert pytest.approx(fast - base_fast, abs=0.01) == calculate_tag_up_time(
        speed_rating=90.0, distance_ft=90.0
    ) - base_fast
