"""Tests for the authoritative Fielding Responsibility Map (zones.py)."""

from backend.engine.game_engine.fielding_logic.zones import (
    FIELDING_ZONES,
    eligible_positions_for_point,
    is_in_responsibility_zone,
)


def test_expanded_responsibility_zone_bounds_match_spec():
    assert set(FIELDING_ZONES.keys()) == {'C', 'P', '1B', '2B', 'SS', '3B', 'LF', 'CF', 'RF'}

    assert (FIELDING_ZONES['C'].x_min, FIELDING_ZONES['C'].x_max, FIELDING_ZONES['C'].y_min, FIELDING_ZONES['C'].y_max) == (-40.0, 40.0, -30.0, 50.0)
    assert (FIELDING_ZONES['P'].x_min, FIELDING_ZONES['P'].x_max, FIELDING_ZONES['P'].y_min, FIELDING_ZONES['P'].y_max) == (-45.0, 45.0, 25.0, 110.0)
    assert (FIELDING_ZONES['1B'].x_min, FIELDING_ZONES['1B'].x_max, FIELDING_ZONES['1B'].y_min, FIELDING_ZONES['1B'].y_max) == (30.0, 90.0, 35.0, 120.0)
    assert (FIELDING_ZONES['2B'].x_min, FIELDING_ZONES['2B'].x_max, FIELDING_ZONES['2B'].y_min, FIELDING_ZONES['2B'].y_max) == (0.0, 65.0, 65.0, 155.5)
    assert (FIELDING_ZONES['SS'].x_min, FIELDING_ZONES['SS'].x_max, FIELDING_ZONES['SS'].y_min, FIELDING_ZONES['SS'].y_max) == (-65.0, 0.0, 65.0, 155.5)
    assert (FIELDING_ZONES['3B'].x_min, FIELDING_ZONES['3B'].x_max, FIELDING_ZONES['3B'].y_min, FIELDING_ZONES['3B'].y_max) == (-90.0, -30.0, 35.0, 120.0)
    assert (FIELDING_ZONES['LF'].x_min, FIELDING_ZONES['LF'].x_max, FIELDING_ZONES['LF'].y_min, FIELDING_ZONES['LF'].y_max) == (None, -40.0, 115.0, None)
    assert (FIELDING_ZONES['CF'].x_min, FIELDING_ZONES['CF'].x_max, FIELDING_ZONES['CF'].y_min, FIELDING_ZONES['CF'].y_max) == (-55.0, 55.0, 145.0, None)
    assert (FIELDING_ZONES['RF'].x_min, FIELDING_ZONES['RF'].x_max, FIELDING_ZONES['RF'].y_min, FIELDING_ZONES['RF'].y_max) == (40.0, None, 115.0, None)


def test_converging_zones_return_all_eligible_fielders():
    # Up the middle at 2B depth: P (<=110? no, 115>110), SS, 2B converge at (0, 115)
    mid = eligible_positions_for_point(0.0, 115.0)
    assert 'SS' in mid and '2B' in mid

    # Left-center alley: LF and CF converge at (-45, 200)
    lcf = eligible_positions_for_point(-45.0, 200.0)
    assert set(lcf) == {'LF', 'CF'}

    # Right-center shallow blooper: 2B, CF, RF converge at (48, 150)
    rcf_shallow = eligible_positions_for_point(48.0, 150.0)
    assert set(rcf_shallow) == {'2B', 'CF', 'RF'}


def test_zone_exclusions_and_margin():
    assert is_in_responsibility_zone('P', 0.0, 115.0) is False
    assert is_in_responsibility_zone('1B', 60.0, 125.0) is False
    assert is_in_responsibility_zone('1B', 60.0, 125.0, margin_ft=8.0) is True
    assert is_in_responsibility_zone('C', 0.0, 20.0) is True
    assert 'C' not in eligible_positions_for_point(0.0, 20.0, include_catcher=False)
    assert 'C' in eligible_positions_for_point(0.0, 20.0, include_catcher=True)
