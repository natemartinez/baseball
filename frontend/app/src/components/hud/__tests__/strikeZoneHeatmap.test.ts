import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_ZONE_XWOBA,
  buildOuterLZonePolygons,
  getZoneXwoba,
  mirrorChaseHorizontalForSide,
  mirrorZoneIdForSide,
  resolveCornerQuadrantHeat,
  resolveInnerZoneHeat,
  resolveZoneHeatColor,
} from '../strikeZoneHeatmap.ts';

function extractAlpha(rgba: string): number {
  const match = rgba.match(/^rgba\(\d+,\s*\d+,\s*\d+,\s*([0-9.]+)\)$/);
  assert.ok(match, `Expected rgba string, got: ${rgba}`);
  return Number(match[1]);
}

describe('Strike zone heatmap handedness, corner blending, and diverging xwOBA scale', () => {
  const zoneXwoba = {
    'upper-in': 0.48,
    'upper-middle': 0.35,
    'upper-away': 0.22,
    'middle-in': 0.42,
    'heart': 0.315,
    'middle-away': 0.28,
    'lower-in': 0.38,
    'lower-middle': 0.31,
    'lower-away': 0.20,
    'chase-high': 0.36,
    'chase-low': 0.20,
    'chase-in': 0.28,
    'chase-away': 0.44,
  };

  it('keeps in/away columns fixed for right-handed batters', () => {
    const grid = resolveInnerZoneHeat(zoneXwoba, 'R');
    assert.deepEqual(
      grid.map((row) => row.map((cell) => cell.zoneId)),
      [
        ['upper-in', 'upper-middle', 'upper-away'],
        ['middle-in', 'heart', 'middle-away'],
        ['lower-in', 'lower-middle', 'lower-away'],
      ],
    );
    assert.equal(grid[0][0].xwoba, 0.48);
    assert.equal(grid[0][2].xwoba, 0.22);
  });

  it('mirrors inner in/away columns for left-handed batters', () => {
    const grid = resolveInnerZoneHeat(zoneXwoba, 'L');
    assert.deepEqual(
      grid.map((row) => row.map((cell) => cell.zoneId)),
      [
        ['upper-away', 'upper-middle', 'upper-in'],
        ['middle-away', 'heart', 'middle-in'],
        ['lower-away', 'lower-middle', 'lower-in'],
      ],
    );
    assert.equal(grid[0][0].xwoba, 0.22);
    assert.equal(grid[0][2].xwoba, 0.48);
    assert.equal(grid[1][1].zoneId, 'heart');
  });

  it('mirrors inner and horizontal chase zone IDs identically for LHB', () => {
    assert.equal(mirrorZoneIdForSide('upper-in', 'R'), 'upper-in');
    assert.equal(mirrorZoneIdForSide('upper-in', 'L'), 'upper-away');
    assert.equal(mirrorZoneIdForSide('upper-away', 'L'), 'upper-in');
    assert.equal(mirrorZoneIdForSide('heart', 'L'), 'heart');
    assert.equal(mirrorZoneIdForSide('chase-high', 'L'), 'chase-high');
    assert.equal(mirrorZoneIdForSide('chase-in', 'L'), 'chase-away');
    assert.equal(mirrorZoneIdForSide('chase-away', 'L'), 'chase-in');
    assert.equal(mirrorChaseHorizontalForSide('chase-in', 'R'), 'chase-in');
    assert.equal(mirrorChaseHorizontalForSide('chase-in', 'L'), 'chase-away');
    assert.equal(mirrorChaseHorizontalForSide('chase-away', 'L'), 'chase-in');
  });

  it('blends adjacent chase zones for each corner quadrant for right-handed batters', () => {
    const corners = resolveCornerQuadrantHeat(zoneXwoba, 'R');
    assert.deepEqual(
      corners.map((corner) => ({
        id: corner.id,
        xwoba: corner.xwoba,
        zones: corner.zones,
      })),
      [
        { id: 'top-left', xwoba: 0.32, zones: ['chase-high', 'chase-in'] },
        { id: 'top-right', xwoba: 0.4, zones: ['chase-high', 'chase-away'] },
        { id: 'bottom-left', xwoba: 0.24, zones: ['chase-low', 'chase-in'] },
        { id: 'bottom-right', xwoba: 0.32, zones: ['chase-low', 'chase-away'] },
      ],
    );
  });

  it('mirrors corner quadrant chase blending for left-handed batters', () => {
    const corners = resolveCornerQuadrantHeat(zoneXwoba, 'L');
    assert.deepEqual(
      corners.map((corner) => ({
        id: corner.id,
        xwoba: corner.xwoba,
        zones: corner.zones,
      })),
      [
        { id: 'top-left', xwoba: 0.4, zones: ['chase-high', 'chase-away'] },
        { id: 'top-right', xwoba: 0.32, zones: ['chase-high', 'chase-in'] },
        { id: 'bottom-left', xwoba: 0.32, zones: ['chase-low', 'chase-away'] },
        { id: 'bottom-right', xwoba: 0.24, zones: ['chase-low', 'chase-in'] },
      ],
    );
  });

  it('falls back to neutral xwOBA 0.315 when keys are missing and preserves 0.0', () => {
    assert.equal(DEFAULT_ZONE_XWOBA, 0.315);
    assert.equal(getZoneXwoba({}, 'heart'), 0.315);
    assert.equal(getZoneXwoba({ heart: Number.NaN }, 'heart'), 0.315);
    assert.equal(getZoneXwoba({ heart: 0.0 }, 'heart'), 0.0);

    const corners = resolveCornerQuadrantHeat({}, 'R');
    for (const corner of corners) {
      assert.equal(corner.xwoba, DEFAULT_ZONE_XWOBA);
    }
    const grid = resolveInnerZoneHeat({ 'upper-away': 0.0 }, 'L');
    assert.equal(grid[0][0].xwoba, 0.0);
    assert.equal(grid[0][2].xwoba, DEFAULT_ZONE_XWOBA);
  });

  it('returns transparent for the neutral xwOBA band [0.310, 0.320] and non-finite inputs', () => {
    for (const value of [0.31, 0.315, 0.32, Number.NaN, Number.POSITIVE_INFINITY]) {
      assert.equal(resolveZoneHeatColor(value, 'field'), 'transparent');
      assert.equal(resolveZoneHeatColor(value, 'selector'), 'transparent');
    }
  });

  it('ramps cold xwOBA (< 0.310) in blue down to clamp 0.200 and preserves 0.0', () => {
    for (const [variant, maxAlpha] of [['field', 0.55], ['selector', 0.65]] as const) {
      const mildCold = resolveZoneHeatColor(0.28, variant);
      const midCold = resolveZoneHeatColor(0.255, variant);
      const clampCold = resolveZoneHeatColor(0.2, variant);
      const belowClamp = resolveZoneHeatColor(0.12, variant);
      const zeroCold = resolveZoneHeatColor(0.0, variant);

      for (const color of [mildCold, midCold, clampCold, belowClamp, zeroCold]) {
        assert.match(color, /^rgba\(37, 99, 235, /);
      }

      const aMild = extractAlpha(mildCold);
      const aMid = extractAlpha(midCold);
      const aClamp = extractAlpha(clampCold);
      const aBelow = extractAlpha(belowClamp);
      const aZero = extractAlpha(zeroCold);

      assert.ok(aMild > 0 && aMild < aMid);
      assert.ok(aMid < aClamp);
      assert.equal(aClamp, maxAlpha);
      assert.equal(aBelow, maxAlpha);
      assert.equal(aZero, maxAlpha);
    }
  });

  it('ramps hot xwOBA (> 0.320) in red up to clamp 0.480', () => {
    for (const [variant, maxAlpha] of [['field', 0.55], ['selector', 0.65]] as const) {
      const mildHot = resolveZoneHeatColor(0.35, variant);
      const midHot = resolveZoneHeatColor(0.4, variant);
      const clampHot = resolveZoneHeatColor(0.48, variant);
      const aboveClamp = resolveZoneHeatColor(0.62, variant);

      for (const color of [mildHot, midHot, clampHot, aboveClamp]) {
        assert.match(color, /^rgba\(220, 38, 38, /);
      }

      const aMild = extractAlpha(mildHot);
      const aMid = extractAlpha(midHot);
      const aClamp = extractAlpha(clampHot);
      const aAbove = extractAlpha(aboveClamp);

      assert.ok(aMild > 0 && aMild < aMid);
      assert.ok(aMid < aClamp);
      assert.equal(aClamp, maxAlpha);
      assert.equal(aAbove, maxAlpha);
    }
  });

  it('builds four L-shaped outer polygons wrapping the inner 3x3 corners', () => {
    const polygons = buildOuterLZonePolygons({
      outerWidth: 266,
      outerHeight: 262,
      innerLeft: 40,
      innerTop: 38,
      innerRight: 226,
      innerBottom: 224,
    });
    assert.equal(polygons['top-left'], '0,0 133,0 133,38 40,38 40,131 0,131');
    assert.equal(polygons['top-right'], '133,0 266,0 266,131 226,131 226,38 133,38');
    assert.equal(polygons['bottom-left'], '0,131 40,131 40,224 133,224 133,262 0,262');
    assert.equal(polygons['bottom-right'], '226,131 266,131 266,262 133,262 133,224 226,224');
  });
});
