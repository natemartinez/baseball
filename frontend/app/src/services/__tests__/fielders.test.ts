import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  FIELDERS,
  FIELDING_ZONES,
  buildZonePolygonStatcast,
  fielderResponsibleFor,
  fielderForLanding,
  isPointInFieldingZone,
  type FieldingZoneDef,
} from '../fielders';

describe('fielders service responsibility radius', () => {
  it('defines responsibility_radius for all fielders', () => {
    assert.equal(FIELDERS.length, 9);
    for (const fielder of FIELDERS) {
      assert.ok(fielder.responsibility_radius > 0);
      assert.equal((fielder as any).radius, undefined);
    }
  });

  it('determines responsible fielder using fielderResponsibleFor', () => {
    const cf = fielderResponsibleFor(0, 335);
    assert.equal(cf?.id, 'CF');
    assert.equal(cf?.responsibility_radius, 68);

    const lf = fielderResponsibleFor(-122, 268);
    assert.equal(lf?.id, 'LF');
    assert.equal(lf?.responsibility_radius, 64);

    const rf = fielderResponsibleFor(122, 268);
    assert.equal(rf?.id, 'RF');
    assert.equal(rf?.responsibility_radius, 64);
  });

  it('provides backward-compatible fielderForLanding alias', () => {
    assert.equal(fielderForLanding, fielderResponsibleFor);
  });
});

describe('FIELDING_ZONES CF 12-wedge geometry', () => {
  it('matches authoritative CF 12-wedge and infield bounds', () => {
    const byId = Object.fromEntries(FIELDING_ZONES.map((z) => [z.id, z]));
    assert.deepEqual(Object.keys(byId).sort(), ['1B', '2B', '3B', 'C', 'CF', 'LF', 'P', 'RF', 'SS']);

    assert.deepEqual([byId.C.xMin, byId.C.xMax, byId.C.yMin, byId.C.yMax], [-40, 40, -30, 50]);
    assert.deepEqual([byId.P.xMin, byId.P.xMax, byId.P.yMin, byId.P.yMax], [-15, 15, 25, 80]);
    assert.deepEqual([byId['1B'].xMin, byId['1B'].xMax, byId['1B'].yMin, byId['1B'].yMax], [15, 90, 35, 120]);
    assert.deepEqual([byId['3B'].xMin, byId['3B'].xMax, byId['3B'].yMin, byId['3B'].yMax], [-90, -15, 35, 120]);
    assert.deepEqual([byId.SS.xMin, byId.SS.xMax, byId.SS.yMin, byId.SS.yMax], [-65, 0, 65, 155]);
    assert.deepEqual([byId['2B'].xMin, byId['2B'].xMax, byId['2B'].yMin, byId['2B'].yMax], [0, 65, 65, 155]);
    assert.deepEqual([byId.CF.yMin, byId.CF.angleMinDeg, byId.CF.angleMaxDeg], [145, -22.5, 22.5]);
    assert.deepEqual([byId.LF.xMax, byId.LF.yMin, byId.LF.angleMaxDeg], [-40, 115, -15]);
    assert.deepEqual([byId.RF.xMin, byId.RF.yMin, byId.RF.angleMinDeg], [40, 115, 15]);
  });

  it('evaluates wedge containment, 7.5 deg overlaps, y<=0 safety, and 0.0 bounds', () => {
    const byId = Object.fromEntries(FIELDING_ZONES.map((z) => [z.id, z]));

    // -18 deg at y=300 (x=-97.5): LF + CF overlap
    assert.equal(isPointInFieldingZone(byId.LF, -97.5, 300), true);
    assert.equal(isPointInFieldingZone(byId.CF, -97.5, 300), true);
    assert.equal(isPointInFieldingZone(byId.RF, -97.5, 300), false);

    // +18 deg at y=300 (x=+97.5): CF + RF overlap
    assert.equal(isPointInFieldingZone(byId.CF, 97.5, 300), true);
    assert.equal(isPointInFieldingZone(byId.RF, 97.5, 300), true);
    assert.equal(isPointInFieldingZone(byId.LF, 97.5, 300), false);

    // Behind plate (0, -15): never in outfield wedges even with huge margin
    assert.equal(isPointInFieldingZone(byId.CF, 0, -15), false);
    assert.equal(isPointInFieldingZone(byId.CF, 0, -15, 200), false);
    assert.equal(isPointInFieldingZone(byId.C, 0, -15), true);

    // Margin slack on CF boundary
    assert.equal(isPointInFieldingZone(byId.CF, 105.65, 226.58, 0), false);
    assert.equal(isPointInFieldingZone(byId.CF, 105.65, 226.58, 15), true);

    // 0.0 angle boundary safety
    const rightOnly: FieldingZoneDef = {
      id: 'CF',
      xMin: null,
      xMax: null,
      yMin: 100,
      yMax: null,
      angleMinDeg: 0,
      angleMaxDeg: null,
      color: '#000',
    };
    assert.equal(isPointInFieldingZone(rightOnly, -5, 150), false);
    assert.equal(isPointInFieldingZone(rightOnly, 5, 150), true);
  });

  it('builds exact box vertices for infield zones and clipped curved wedges for outfield zones', () => {
    const byId = Object.fromEntries(FIELDING_ZONES.map((z) => [z.id, z]));

    const pPoly = buildZonePolygonStatcast(byId.P);
    assert.deepEqual(pPoly, [
      [-15, 25],
      [15, 25],
      [15, 80],
      [-15, 80],
    ]);

    const cfPoly = buildZonePolygonStatcast(byId.CF, 420);
    assert.ok(cfPoly.length >= 6);
    for (const [x, y] of cfPoly) {
      assert.ok(y >= 145 - 1e-6, `CF vertex y=${y} below yMin`);
      assert.ok(Math.hypot(x, y) <= 420 + 1e-6, `CF vertex radius exceeded maxRadiusFt`);
      assert.ok(isPointInFieldingZone(byId.CF, x, y, 1e-4), `CF vertex (${x}, ${y}) outside CF zone`);
    }

    const lfPoly = buildZonePolygonStatcast(byId.LF, 420);
    assert.ok(lfPoly.length >= 6);
    for (const [x, y] of lfPoly) {
      assert.ok(x <= -40 + 1e-6, `LF vertex x=${x} > -40`);
      assert.ok(y >= 115 - 1e-6, `LF vertex y=${y} < 115`);
      assert.ok(Math.hypot(x, y) <= 420 + 1e-6, `LF vertex radius exceeded maxRadiusFt`);
      assert.ok(isPointInFieldingZone(byId.LF, x, y, 1e-4), `LF vertex (${x}, ${y}) outside LF zone`);
    }

    const rfPoly = buildZonePolygonStatcast(byId.RF, 420);
    assert.ok(rfPoly.length >= 6);
    for (const [x, y] of rfPoly) {
      assert.ok(x >= 40 - 1e-6, `RF vertex x=${x} < 40`);
      assert.ok(y >= 115 - 1e-6, `RF vertex y=${y} < 115`);
      assert.ok(Math.hypot(x, y) <= 420 + 1e-6, `RF vertex radius exceeded maxRadiusFt`);
      assert.ok(isPointInFieldingZone(byId.RF, x, y, 1e-4), `RF vertex (${x}, ${y}) outside RF zone`);
    }
  });

  it('produces exact ray vertices along -22.5/+22.5 deg for CF and -15/+15 deg + x=±40 clips for LF/RF', () => {
    const byId = Object.fromEntries(FIELDING_ZONES.map((z) => [z.id, z]));
    const cfPoly = buildZonePolygonStatcast(byId.CF, 420);
    const hasLeftRayOuter = cfPoly.some(([x, y]) => {
      const r = Math.hypot(x, y);
      const deg = (Math.atan2(x, y) * 180) / Math.PI;
      return r >= 350 && r <= 420.01 && Math.abs(deg - (-22.5)) < 0.1;
    });
    const hasRightRayOuter = cfPoly.some(([x, y]) => {
      const r = Math.hypot(x, y);
      const deg = (Math.atan2(x, y) * 180) / Math.PI;
      return r >= 350 && r <= 420.01 && Math.abs(deg - 22.5) < 0.1;
    });
    const hasLeftRayYMin = cfPoly.some(([x, y]) => {
      const deg = (Math.atan2(x, y) * 180) / Math.PI;
      return Math.abs(y - 145) < 1e-3 && Math.abs(deg - (-22.5)) < 0.1;
    });
    const hasRightRayYMin = cfPoly.some(([x, y]) => {
      const deg = (Math.atan2(x, y) * 180) / Math.PI;
      return Math.abs(y - 145) < 1e-3 && Math.abs(deg - 22.5) < 0.1;
    });
    assert.ok(hasLeftRayOuter, 'CF polygon must include outer -22.5 deg ray vertex');
    assert.ok(hasRightRayOuter, 'CF polygon must include outer +22.5 deg ray vertex');
    assert.ok(hasLeftRayYMin, 'CF polygon must clip -22.5 deg ray at y=145');
    assert.ok(hasRightRayYMin, 'CF polygon must clip +22.5 deg ray at y=145');

    const lfPoly = buildZonePolygonStatcast(byId.LF, 410);
    assert.ok(lfPoly.some(([x, y]) => Math.abs(x - (-40)) < 1e-3 && y > 140), 'LF must clip at x = -40');
    assert.ok(
      lfPoly.some(([x, y]) => Math.hypot(x, y) >= 409 && Math.abs((Math.atan2(x, y) * 180) / Math.PI - (-15)) < 0.1),
      'LF must reach -15 deg ray at outer radius',
    );

    const rfPoly = buildZonePolygonStatcast(byId.RF, 410);
    assert.ok(rfPoly.some(([x, y]) => Math.abs(x - 40) < 1e-3 && y > 140), 'RF must clip at x = +40');
    assert.ok(
      rfPoly.some(([x, y]) => Math.hypot(x, y) >= 409 && Math.abs((Math.atan2(x, y) * 180) / Math.PI - 15) < 0.1),
      'RF must reach +15 deg ray at outer radius',
    );
  });
});
