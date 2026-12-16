import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  ARRIVAL_GRACE_MS,
  DEFAULT_BAT_SPEC,
  aimPivot,
  batAxisDirection,
  batAxisPoint,
  computeCpuBatPose,
  computeHumanTimingOffsetMs,
  computePitchCompletionS,
  resolveBatterSide,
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

  it('points left-handed bats left and right-handed bats right', () => {
    assert.ok(batAxisDirection(DEFAULT_BAT_SPEC.contact_angle_rad, 'L').x < 0);
    assert.ok(batAxisDirection(DEFAULT_BAT_SPEC.contact_angle_rad, 'R').x > 0);
  });

  it('resolves batter side from handedness without pitch-dependent switching', () => {
    assert.equal(resolveBatterSide('L', 'R'), 'L');
    assert.equal(resolveBatterSide('R', 'L'), 'R');
    assert.equal(resolveBatterSide('S', 'R'), 'L');
    assert.equal(resolveBatterSide('S', 'L'), 'R');
  });

  it('scales swing duration with BatSpec dwell/sweep/follow', () => {
    const spec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.05, dwell_s: 0.08, follow_s: 0.05 };
    assert.equal(swingDurationMs(spec), 180);
    assert.equal(swingYawAt(0.5, 0.5, spec), spec.contact_angle_rad);
  });
});

describe('CPU and Human bat pose scheduling', () => {
  it('triggers CPU swing at flightTime + timing_offset_ms - sweepMs and returns idle before', () => {
    const spec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.05, dwell_s: 0.08, follow_s: 0.05 };
    const plan = { should_swing: true, aim_x: 0.2, aim_y: 2.4, timing_offset_ms: 0, charge: 0.7, batter_side: 'R' as const };
    const flightTimeMs = 400;
    // Before windup/swing: bat sits ready near aim, not swinging
    const earlyPose = computeCpuBatPose(100, flightTimeMs, plan, spec);
    assert.equal(earlyPose.swinging, false);
    // At ideal plate crossing (t = 400ms), swing is mid-dwell at contact_angle_rad
    const contactPose = computeCpuBatPose(400, flightTimeMs, plan, spec);
    assert.equal(contactPose.swinging, true);
    assert.equal(contactPose.yaw, spec.contact_angle_rad);
  });

  it('computes human timing_offset_ms from swingStartMs + sweep + half dwell vs plate crossing', () => {
    const spec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.05, dwell_s: 0.08, follow_s: 0.05 };
    // Ideally timed release: swingStartMs = pitchStartMs + flightTimeMs - (50 + 40) = pitchStartMs + 310
    const offset = computeHumanTimingOffsetMs(1310, 1000, 400, spec);
    assert.equal(offset, 0);
  });

  it('respects non-default sweep_s, dwell_s, and follow_s timings', () => {
    const customSpec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.04, dwell_s: 0.12, follow_s: 0.04 };
    // Total duration = 200ms: sweep [0, 0.2], dwell [0.2, 0.8], follow [0.8, 1.0].
    assert.equal(swingYawAt(0.5, 0.7, customSpec), customSpec.contact_angle_rad);
    assert.ok(swingYawAt(0.1, 0.7, customSpec) < customSpec.contact_angle_rad);
    assert.ok(swingYawAt(0.9, 0.7, customSpec) > customSpec.contact_angle_rad);

    // Mid-dwell at 40ms + 60ms = 100ms -> swingStartMs = 1000 + 400 - 100 = 1300
    assert.equal(computeHumanTimingOffsetMs(1300, 1000, 400, customSpec), 0);
  });

  it('computes pitch completion duration with batting grace and CPU follow-through', () => {
    const flightS = 0.41;
    const battingComplete = computePitchCompletionS(flightS, { isBatting: true });
    assert.ok(Math.abs(battingComplete - (flightS + ARRIVAL_GRACE_MS / 1000)) < 1e-9);

    const lateCpuComplete = computePitchCompletionS(flightS, {
      isBatting: false,
      batSpec: { ...DEFAULT_BAT_SPEC, dwell_s: 0.08, follow_s: 0.05 },
      cpuSwingPlan: {
        should_swing: true,
        aim_x: 0,
        aim_y: 2.5,
        timing_offset_ms: 40,
        charge: 0.6,
        approach: 'AUTO',
        batter_side: 'R',
      },
    });
    assert.ok(Math.abs(lateCpuComplete - (flightS + 0.04 + 0.04 + 0.05)) < 1e-9);

    const cpuTakeComplete = computePitchCompletionS(flightS, {
      isBatting: false,
      cpuSwingPlan: {
        should_swing: false,
        aim_x: 0,
        aim_y: 2.5,
        timing_offset_ms: 0,
        charge: 0,
        approach: 'AUTO',
        batter_side: 'R',
      },
    });
    assert.equal(cpuTakeComplete, flightS);

    const earlyCpuComplete = computePitchCompletionS(flightS, {
      isBatting: false,
      batSpec: { ...DEFAULT_BAT_SPEC, dwell_s: 0.08, follow_s: 0.05 },
      cpuSwingPlan: {
        should_swing: true,
        aim_x: 0,
        aim_y: 2.5,
        timing_offset_ms: -120,
        charge: 0.5,
        approach: 'AUTO',
        batter_side: 'R',
      },
    });
    assert.equal(earlyCpuComplete, flightS);
  });

  it('handles CPU take, pre-swing, sweep, and post-swing follow-through in computeCpuBatPose', () => {
    const spec = { ...DEFAULT_BAT_SPEC, sweep_s: 0.05, dwell_s: 0.08, follow_s: 0.05 };
    const takePlan = {
      should_swing: false,
      aim_x: 0.1,
      aim_y: 2.4,
      timing_offset_ms: 0,
      charge: 0,
      approach: 'AUTO',
      batter_side: 'R' as const,
    };
    const takePose = computeCpuBatPose(250, 400, takePlan, spec);
    assert.equal(takePose.swinging, false);
    assert.equal(takePose.yaw, spec.contact_angle_rad);

    // The bat side is fixed by the spec; plan.batter_side cannot switch it mid-pitch.
    const planSideIgnored = computeCpuBatPose(250, 400, { ...takePlan, batter_side: 'L' }, spec);
    assert.equal(planSideIgnored.pivot.x, takePose.pivot.x);
    assert.ok(planSideIgnored.pivot.x < takePlan.aim_x);

    const swingPlan = { ...takePlan, should_swing: true, charge: 0.6 };
    // Ideal swingStartMs = 400 - (50 + 40) = 310; pre-swing < 310
    const prePose = computeCpuBatPose(240, 400, swingPlan, spec);
    assert.equal(prePose.swinging, false);
    assert.equal(prePose.yaw, spec.contact_angle_rad);

    // During sweep (t = 325 -> progress < 0.28)
    const sweepPose = computeCpuBatPose(325, 400, swingPlan, spec);
    assert.equal(sweepPose.swinging, true);
    assert.ok(sweepPose.yaw < spec.contact_angle_rad);

    // After swing end (310 + 180 = 490) -> rests at follow-through yaw
    const postPose = computeCpuBatPose(520, 400, swingPlan, spec);
    assert.equal(postPose.swinging, false);
    assert.equal(postPose.yaw, swingYawAt(1, swingPlan.charge, spec));
  });
});
