import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_BAT_SPEC,
  aimPivot,
  batAxisPoint,
  swingDurationMs,
  swingYawAt,
} from '../battingMath';

describe('battingMath visual geometry', () => {
  it('places sweet spot at aim for both R and L batters at contact yaw', () => {
    const specR = { ...DEFAULT_BAT_SPEC, batter_side: 'R' as const };
    const specL = { ...DEFAULT_BAT_SPEC, batter_side: 'L' as const };
    const aim = { x: 0.3, y: 2.6, z: 0 };

    const pivotR = aimPivot(aim, specR);
    const sweetR = batAxisPoint(pivotR, specR.contact_angle_rad, specR.sweet_spot_ft, 'R');
    assert.ok(pivotR.x < aim.x);
    assert.ok(Math.hypot(sweetR.x - aim.x, sweetR.y - aim.y, sweetR.z - aim.z) < 1e-6);

    const pivotL = aimPivot(aim, specL);
    const sweetL = batAxisPoint(pivotL, specL.contact_angle_rad, specL.sweet_spot_ft, 'L');
    assert.ok(pivotL.x > aim.x);
    assert.ok(Math.hypot(sweetL.x - aim.x, sweetL.y - aim.y, sweetL.z - aim.z) < 1e-6);
  });

  it('scales swing duration with BatSpec dwell/sweep/follow', () => {
    const spec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.05, dwell_s: 0.08, follow_s: 0.05 };
    assert.equal(swingDurationMs(spec), 180);
    assert.equal(swingYawAt(0.5, 0.5, spec), spec.contact_angle_rad);
  });
});
