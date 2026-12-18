import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_BAT_LENGTH_FT,
  DEFAULT_BAT_RADIUS_FT,
  DEFAULT_CLEARANCE_MARGIN_FT,
  DEFAULT_TIP_MARGIN_FT,
  STANCE_HANDS_RAISE_FT,
  TOP_HAND_SLIDE_MAX_FT,
  barrelDirectionFromQuat,
  evaluateHelmetClearance,
  solveBatterPose,
  type BatterPhase,
  type BatterPoseInput,
} from '../batterPose';
import {
  resolveBatterHelmetCenter,
  resolveBatterHelmetRadius,
  resolveBatterPlacement,
  resolveBatterStanceHandle,
} from '../batterPlacement';
import { DEFAULT_BAT_SPEC, aimPivot } from '../battingMath';

const CONTACT_AIM = { x: 0, y: 2.5, z: 0 };
const CONTACT_PIVOT = aimPivot(CONTACT_AIM, DEFAULT_BAT_SPEC);
const CONTACT_YAW = DEFAULT_BAT_SPEC.contact_angle_rad;

function makeInput(
  side: 'R' | 'L',
  overrides: Partial<BatterPoseInput> = {},
): BatterPoseInput {
  const placement = resolveBatterPlacement(side);
  return {
    batterSide: side,
    phase: 'STANCE',
    phaseProgress: 0,
    clockSec: 0,
    stanceHandlePos: resolveBatterStanceHandle(placement),
    helmetCenter: resolveBatterHelmetCenter(placement),
    helmetRadius: resolveBatterHelmetRadius(),
    aimPivot: side === 'R' ? CONTACT_PIVOT : { ...CONTACT_PIVOT, x: -CONTACT_PIVOT.x },
    contactYaw: CONTACT_YAW,
    ...overrides,
  };
}

function checkClearance(input: BatterPoseInput, requireTipAboveHelmet = false) {
  const pose = solveBatterPose(input);
  const dir = barrelDirectionFromQuat(pose.batOrientationQuat);
  const clearance = evaluateHelmetClearance({
    handle: pose.batHandleWorldPos,
    barrelDir: dir,
    batLengthFt: DEFAULT_BAT_LENGTH_FT,
    batRadiusFt: DEFAULT_BAT_RADIUS_FT,
    helmetCenter: input.helmetCenter,
    helmetRadius: input.helmetRadius,
    safetyMarginFt: DEFAULT_CLEARANCE_MARGIN_FT,
    tipMarginFt: DEFAULT_TIP_MARGIN_FT,
  });
  const minSegmentDistance =
    input.helmetRadius + DEFAULT_BAT_RADIUS_FT + DEFAULT_CLEARANCE_MARGIN_FT;
  assert.ok(
    clearance.segmentDistanceFt >= minSegmentDistance,
    `clearance failed: side=${input.batterSide} phase=${input.phase} p=${input.phaseProgress} ` +
      `segDist=${clearance.segmentDistanceFt.toFixed(3)} min=${minSegmentDistance.toFixed(3)}`,
  );
  if (requireTipAboveHelmet) {
    assert.ok(
      clearance.tip.y > input.helmetCenter.y + input.helmetRadius + DEFAULT_TIP_MARGIN_FT,
      `tip should clear helmet: side=${input.batterSide} phase=${input.phase} p=${input.phaseProgress} ` +
        `tipY=${clearance.tip.y.toFixed(3)} helmetTop=${(input.helmetCenter.y + input.helmetRadius).toFixed(3)}`,
    );
  }
  return { pose, dir, clearance };
}

describe('batterPose vertical stance and clearance', () => {
  for (const side of ['R', 'L'] as const) {
    it(`holds the bat vertical and away from the plate for ${side}HB stance`, () => {
      const input = makeInput(side);
      const { pose, dir } = checkClearance(input, true);
      assert.ok(dir.y > 0.93, `barrel should point up (${dir.y})`);
      assert.equal(Math.sign(dir.x), side === 'R' ? -1 : 1, 'barrel tilts outward away from plate');
      assert.ok(Math.abs(dir.z) < 1e-6, 'stance tilt must not lean toward catcher');
      assert.ok(dir.y > Math.abs(dir.x));
      assert.deepEqual(pose.batHandleWorldPos, {
        ...input.stanceHandlePos,
        y: input.stanceHandlePos.y + STANCE_HANDS_RAISE_FT,
      });
      assert.equal(pose.handTargets.topHandSlideFt, 0);
      assert.deepEqual(pose.handTargets.bottomHand, pose.batHandleWorldPos);
    });

    it(`keeps helmet clearance across every phase for ${side}HB`, () => {
      const phases: BatterPhase[] = [
        'STANCE',
        'LOAD',
        'SWING_TRANSITION',
        'CONTACT_DWELL',
        'FOLLOW_THROUGH',
        'RECOVERY',
      ];
      const samples = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1];
      for (const phase of phases) {
        for (const progress of samples) {
          checkClearance(makeInput(side, { phase, phaseProgress: progress, clockSec: 0.7 }));
        }
      }
    });
  }
});

describe('batterPose swing transition and contact invariants', () => {
  it('decouples handle translation and rotation easing in SWING_TRANSITION', () => {
    const travelAim = { x: 1.4, y: 2.5, z: 0 };
    const travelPivot = aimPivot(travelAim, DEFAULT_BAT_SPEC);
    const input = makeInput('R', { phase: 'SWING_TRANSITION', aimPivot: travelPivot });
    const stance = solveBatterPose(makeInput('R', { phase: 'STANCE', aimPivot: travelPivot }));
    const quarter = solveBatterPose({ ...input, phaseProgress: 0.25 });
    const contact = solveBatterPose({ ...input, phaseProgress: 1 });

    // Handle eases in cubically; rotation is delayed past 20%.
    const handleFrac =
      Math.abs(quarter.batHandleWorldPos.x - stance.batHandleWorldPos.x) /
      Math.abs(contact.batHandleWorldPos.x - stance.batHandleWorldPos.x);
    assert.ok(handleFrac <= 0.02, `handle should slot slowly early (${handleFrac})`);
    const stanceDir = barrelDirectionFromQuat(stance.batOrientationQuat);
    const quarterDir = barrelDirectionFromQuat(quarter.batOrientationQuat);
    const contactDir = barrelDirectionFromQuat(contact.batOrientationQuat);
    assert.ok(quarterDir.y > stanceDir.y - 0.2, 'barrel stays upright early');
    assert.ok(Math.abs(contactDir.y) < 1e-3, 'barrel reaches horizontal plane at contact');
  });

  it('lands exactly on aimPivot and horizontal contact yaw at end of transition', () => {
    for (const side of ['R', 'L'] as const) {
      const input = makeInput(side);
      const end = solveBatterPose({ ...input, phase: 'SWING_TRANSITION', phaseProgress: 1 });
      assert.deepEqual(end.batHandleWorldPos, input.aimPivot);
      const dir = barrelDirectionFromQuat(end.batOrientationQuat);
      assert.ok(Math.abs(dir.y) < 1e-3);
      const expected = side === 'R' ? { x: Math.cos(CONTACT_YAW), z: -Math.sin(CONTACT_YAW) }
        : { x: -Math.cos(CONTACT_YAW), z: -Math.sin(CONTACT_YAW) };
      assert.ok(Math.abs(dir.x - expected.x) < 1e-3);
      assert.ok(Math.abs(dir.z - expected.z) < 1e-3);
    }
  });

  it('anchors the bottom hand to the handle and caps top-hand slide to swing only', () => {
    for (const side of ['R', 'L'] as const) {
      for (const phase of ['STANCE', 'LOAD', 'CONTACT_DWELL', 'FOLLOW_THROUGH', 'RECOVERY'] as const) {
        const input = makeInput(side, { phase, phaseProgress: 0.5 });
        const pose = solveBatterPose(input);
        assert.equal(pose.handTargets.topHandSlideFt, 0, `${side} ${phase} should not slide`);
        assert.deepEqual(pose.handTargets.bottomHand, pose.batHandleWorldPos);
      }
      for (const progress of [0, 0.25, 0.5, 0.75, 1]) {
        const input = makeInput(side, { phase: 'SWING_TRANSITION', phaseProgress: progress });
        const pose = solveBatterPose(input);
        assert.ok(pose.handTargets.topHandSlideFt >= 0);
        assert.ok(pose.handTargets.topHandSlideFt <= TOP_HAND_SLIDE_MAX_FT);
        assert.deepEqual(pose.handTargets.bottomHand, pose.batHandleWorldPos);
      }
    }
  });

  it('splits RECOVERY at phaseProgress=0.5 through a valid explicit waypoint', () => {
    const input = makeInput('R');
    // Outward/high waypoint away from the helmet (away from plate normal for RHB is +x side).
    const waypointPos = {
      x: input.stanceHandlePos.x + 0.35,
      y: input.stanceHandlePos.y + 0.35,
      z: input.stanceHandlePos.z,
    };
    const waypointQuat = solveBatterPose({ ...input, phase: 'STANCE' }).batOrientationQuat;
    const mid = solveBatterPose({
      ...input,
      phase: 'RECOVERY',
      phaseProgress: 0.5,
      highFrontSideHandlePos: waypointPos,
      highFrontSideQuat: waypointQuat,
    });
    assert.deepEqual(mid.batHandleWorldPos, waypointPos);
    assert.ok(Math.abs(mid.batOrientationQuat.y - waypointQuat.y) < 1e-3);
    checkClearance({
      ...input,
      phase: 'RECOVERY',
      phaseProgress: 0.5,
      highFrontSideHandlePos: waypointPos,
      highFrontSideQuat: waypointQuat,
    });
  });

  it('keeps stance pose mirrored for left and right handed batters', () => {
    const right = solveBatterPose(makeInput('R'));
    const left = solveBatterPose(makeInput('L'));
    const rightDir = barrelDirectionFromQuat(right.batOrientationQuat);
    const leftDir = barrelDirectionFromQuat(left.batOrientationQuat);
    assert.ok(Math.abs(rightDir.y - leftDir.y) < 1e-6);
    assert.ok(Math.abs(rightDir.x + leftDir.x) < 1e-6);
    assert.ok(Math.abs(right.batHandleWorldPos.x + left.batHandleWorldPos.x) < 1e-6);
  });

  it('keeps the body still while hands and bat subtly move before the pitch', () => {
    for (const side of ['R', 'L'] as const) {
      const a = solveBatterPose(makeInput(side, { phase: 'STANCE', clockSec: 0 }));
      const b = solveBatterPose(makeInput(side, { phase: 'STANCE', clockSec: 0.7 }));
      for (const pose of [a, b]) {
        assert.equal(pose.torsoYaw, 0);
        assert.equal(pose.torsoLean, 0);
        assert.equal(pose.hipShift, 0);
      }
      const dx = b.batHandleWorldPos.x - a.batHandleWorldPos.x;
      const dy = b.batHandleWorldPos.y - a.batHandleWorldPos.y;
      const dz = b.batHandleWorldPos.z - a.batHandleWorldPos.z;
      const motion = Math.hypot(dx, dy, dz);
      assert.ok(motion > 0.004 && motion < 0.06, `expected subtle hand motion, got ${motion}`);
      assert.deepEqual(b.handTargets.bottomHand, b.batHandleWorldPos);
      assert.deepEqual(b.handTargets.topHand, b.batHandleWorldPos);
    }
  });

  it('lifts hands up and away from the pitcher during pitch flight for both sides', () => {
    for (const side of ['R', 'L'] as const) {
      const idle = solveBatterPose(
        makeInput(side, { phase: 'STANCE', clockSec: 0.7, pitchLift: 0 }),
      );
      const lifted = solveBatterPose(
        makeInput(side, { phase: 'STANCE', clockSec: 0.7, pitchLift: 1 }),
      );
      assert.ok(lifted.batHandleWorldPos.y > idle.batHandleWorldPos.y + 0.05);
      assert.ok(lifted.batHandleWorldPos.z > idle.batHandleWorldPos.z + 0.04);
      assert.equal(lifted.torsoYaw, 0);
      assert.equal(lifted.torsoLean, 0);
      assert.equal(lifted.hipShift, 0);
      assert.deepEqual(lifted.handTargets.bottomHand, lifted.batHandleWorldPos);
      checkClearance(
        makeInput(side, { phase: 'STANCE', clockSec: 0.7, pitchLift: 1 }),
        true,
      );
    }
  });
});
