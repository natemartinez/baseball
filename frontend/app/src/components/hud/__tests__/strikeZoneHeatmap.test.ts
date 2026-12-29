import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_ZONE_SLG,
  buildOuterLZonePolygons,
  resolveCornerQuadrantHeat,
  resolveInnerZoneHeat,
  resolveZoneHeatColor,
} from '../strikeZoneHeatmap.ts';

describe('Strike zone heatmap handedness and corner blending', () => {
  const hotZones = {
    'upper-in': 0.9,
    'upper-middle': 0.5,
    'upper-away': 0.2,
    'middle-in': 0.8,
    'heart': 0.4,
    'middle-away': 0.3,
    'lower-in': 0.7,
    'lower-middle': 0.45,
    'lower-away': 0.25,
    'chase-high': 0.6,
    'chase-low': 0.2,
    'chase-in': 0.4,
    'chase-away': 0.8,
  };

  it('keeps in/away columns fixed for right-handed batters', () => {
    const grid = resolveInnerZoneHeat(hotZones, 'R');
    assert.deepEqual(
      grid.map((row) => row.map((cell) => cell.zoneId)),
      [
        ['upper-in', 'upper-middle', 'upper-away'],
        ['middle-in', 'heart', 'middle-away'],
        ['lower-in', 'lower-middle', 'lower-away'],
      ],
    );
    assert.equal(grid[0][0].slg, 0.9);
    assert.equal(grid[0][2].slg, 0.2);
  });

  it('mirrors inner in/away columns for left-handed batters', () => {
    const grid = resolveInnerZoneHeat(hotZones, 'L');
    assert.deepEqual(
      grid.map((row) => row.map((cell) => cell.zoneId)),
      [
        ['upper-away', 'upper-middle', 'upper-in'],
        ['middle-away', 'heart', 'middle-in'],
        ['lower-away', 'lower-middle', 'lower-in'],
      ],
    );
    assert.equal(grid[0][0].slg, 0.2);
    assert.equal(grid[0][2].slg, 0.9);
    assert.equal(grid[1][1].zoneId, 'heart');
  });

  it('blends adjacent chase zones for each corner quadrant for right-handed batters', () => {
    const corners = resolveCornerQuadrantHeat(hotZones, 'R');
    assert.deepEqual(
      corners.map((corner) => ({
        id: corner.id,
        slg: corner.slg,
        zones: corner.zones,
      })),
      [
        { id: 'top-left', slg: 0.5, zones: ['chase-high', 'chase-in'] },
        { id: 'top-right', slg: 0.7, zones: ['chase-high', 'chase-away'] },
        { id: 'bottom-left', slg: 0.3, zones: ['chase-low', 'chase-in'] },
        { id: 'bottom-right', slg: 0.5, zones: ['chase-low', 'chase-away'] },
      ],
    );
  });

  it('mirrors corner quadrant chase blending for left-handed batters', () => {
    const corners = resolveCornerQuadrantHeat(hotZones, 'L');
    assert.deepEqual(
      corners.map((corner) => ({
        id: corner.id,
        slg: corner.slg,
        zones: corner.zones,
      })),
      [
        { id: 'top-left', slg: 0.7, zones: ['chase-high', 'chase-away'] },
        { id: 'top-right', slg: 0.5, zones: ['chase-high', 'chase-in'] },
        { id: 'bottom-left', slg: 0.5, zones: ['chase-low', 'chase-away'] },
        { id: 'bottom-right', slg: 0.3, zones: ['chase-low', 'chase-in'] },
      ],
    );
  });

  it('falls back to the neutral zone SLG when keys are missing', () => {
    const corners = resolveCornerQuadrantHeat({}, 'R');
    for (const corner of corners) {
      assert.equal(corner.slg, DEFAULT_ZONE_SLG);
    }
    const grid = resolveInnerZoneHeat({}, 'L');
    assert.equal(grid[0][0].slg, DEFAULT_ZONE_SLG);
  });

  it('maps hot and cold SLG values to distinct red and blue fills', () => {
    const hot = resolveZoneHeatColor(0.9, 'field');
    const cold = resolveZoneHeatColor(0.1, 'field');
    assert.notEqual(hot, cold);
    assert.match(hot, /rgba\(220, 38, 38/);
    assert.match(cold, /rgba\(37, 99, 235/);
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
