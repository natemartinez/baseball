"""Tests for the authoritative Fielding Responsibility Map (zones.py)."""

from backend.engine.game_engine.fielding_logic.zones import (
    FIELDING_ZONES,
    FieldingZone,
    eligible_positions_for_point,
    is_in_responsibility_zone,
)


def test_cf_12_wedge_and_expanded_infield_zone_bounds():
    assert set(FIELDING_ZONES.keys()) == {'C', 'P', '1B', '2B', 'SS', '3B', 'LF', 'CF', 'RF'}
    assert (FIELDING_ZONES['C'].x_min, FIELDING_ZONES['C'].x_max, FIELDING_ZONES['C'].y_min, FIELDING_ZONES['C'].y_max) == (-40.0, 40.0, -30.0, 50.0)
    assert (FIELDING_ZONES['P'].x_min, FIELDING_ZONES['P'].x_max, FIELDING_ZONES['P'].y_min, FIELDING_ZONES['P'].y_max) == (-15.0, 15.0, 25.0, 80.0)
    assert (FIELDING_ZONES['1B'].x_min, FIELDING_ZONES['1B'].x_max, FIELDING_ZONES['1B'].y_min, FIELDING_ZONES['1B'].y_max) == (15.0, 90.0, 35.0, 120.0)
    assert (FIELDING_ZONES['3B'].x_min, FIELDING_ZONES['3B'].x_max, FIELDING_ZONES['3B'].y_min, FIELDING_ZONES['3B'].y_max) == (-90.0, -15.0, 35.0, 120.0)
    assert (FIELDING_ZONES['SS'].x_min, FIELDING_ZONES['SS'].x_max, FIELDING_ZONES['SS'].y_min, FIELDING_ZONES['SS'].y_max) == (-65.0, 0.0, 65.0, 155.0)
    assert (FIELDING_ZONES['2B'].x_min, FIELDING_ZONES['2B'].x_max, FIELDING_ZONES['2B'].y_min, FIELDING_ZONES['2B'].y_max) == (0.0, 65.0, 65.0, 155.0)
    assert (FIELDING_ZONES['CF'].angle_min_deg, FIELDING_ZONES['CF'].angle_max_deg, FIELDING_ZONES['CF'].y_min) == (-22.5, 22.5, 145.0)
    assert (FIELDING_ZONES['LF'].x_max, FIELDING_ZONES['LF'].y_min, FIELDING_ZONES['LF'].angle_max_deg) == (-40.0, 115.0, -15.0)
    assert (FIELDING_ZONES['RF'].x_min, FIELDING_ZONES['RF'].y_min, FIELDING_ZONES['RF'].angle_min_deg) == (40.0, 115.0, 15.0)


def test_outfield_7_5_deg_overlap_wedges_and_zero_plate_safety():
    # -18 deg at y=300 (x=-97.5): inside both LF (<= -15 deg) and CF (-22.5..22.5 deg)
    assert set(eligible_positions_for_point(-97.5, 300.0)) == {'LF', 'CF'}
    # +18 deg at y=300 (x=+97.5): inside both CF and RF
    assert set(eligible_positions_for_point(97.5, 300.0)) == {'CF', 'RF'}
    # -30 deg at y=300 (x=-173.2): LF only
    assert set(eligible_positions_for_point(-173.2, 300.0)) == {'LF'}
    # Shallow corner (-35, 120): SS only, LF excluded by x <= -40
    assert 'LF' not in eligible_positions_for_point(-35.0, 120.0)
    # P excludes (20, 60) and (0, 95); x=0 / y<=0 behind plate resolves to C only
    assert is_in_responsibility_zone('P', 20.0, 60.0) is False
    assert is_in_responsibility_zone('P', 0.0, 95.0) is False
    assert is_in_responsibility_zone('CF', 0.0, -15.0) is False
    assert is_in_responsibility_zone('CF', 0.0, -15.0, margin_ft=200.0) is False
    assert is_in_responsibility_zone('C', 0.0, -15.0) is True
    assert is_in_responsibility_zone('CF', 0.0, 200.0) is True


def test_converging_zones_return_all_eligible_fielders():
    # Up the middle at 2B depth: SS and 2B converge at (0, 115)
    mid = eligible_positions_for_point(0.0, 115.0)
    assert 'SS' in mid and '2B' in mid

    # Straightaway left-center (-45, 200 -> -12.7 deg): CF only (LF ends at -15 deg)
    assert eligible_positions_for_point(-45.0, 200.0) == ('CF',)

    # Right-center shallow blooper (48, 150 -> +17.7 deg): 2B, CF, RF converge
    rcf_shallow = eligible_positions_for_point(48.0, 150.0)
    assert set(rcf_shallow) == {'2B', 'CF', 'RF'}


def test_zone_exclusions_margin_and_zero_angle_safety():
    assert is_in_responsibility_zone('P', 0.0, 115.0) is False
    assert is_in_responsibility_zone('1B', 60.0, 125.0) is False
    assert is_in_responsibility_zone('1B', 60.0, 125.0, margin_ft=8.0) is True
    assert is_in_responsibility_zone('C', 0.0, 20.0) is True
    assert 'C' not in eligible_positions_for_point(0.0, 20.0, include_catcher=False)
    assert 'C' in eligible_positions_for_point(0.0, 20.0, include_catcher=True)

    # Angular lateral slack via margin_ft on CF edge (25 deg at r=250 -> ~10.9 ft past 22.5 deg ray)
    assert is_in_responsibility_zone('CF', 105.65, 226.58) is False
    assert is_in_responsibility_zone('CF', 105.65, 226.58, margin_ft=15.0) is True

    # 0.0 angle bounds must not be skipped as falsy
    right_half = FieldingZone('TEST_R', None, None, 100.0, None, angle_min_deg=0.0, angle_max_deg=None)
    assert right_half.contains(-5.0, 150.0) is False
    assert right_half.contains(5.0, 150.0) is True
