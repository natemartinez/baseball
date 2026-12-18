export type BatterSide = 'R' | 'L';

export type BatterPhase =
  | 'STANCE'
  | 'LOAD'
  | 'SWING_TRANSITION'
  | 'CONTACT_DWELL'
  | 'FOLLOW_THROUGH'
  | 'RECOVERY';

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export interface Quat {
  x: number;
  y: number;
  z: number;
  w: number;
}

export interface BatterPoseInput {
  batterSide: BatterSide;
  phase: BatterPhase;
  /** Normalized progress within current phase [0, 1]. */
  phaseProgress: number;
  /** Overall elapsed/idle clock for subtle stance/load sway. */
  clockSec: number;
  /** Current handle grip position from batterPlacement.ts. */
  stanceHandlePos: Vec3;
  /** Helmet center & radius in world space. */
  helmetCenter: Vec3;
  helmetRadius: number;
  /** Authoritative contact geometry from existing swing helpers. */
  aimPivot: Vec3;
  contactYaw: number;
  /** Optional explicit waypoint override for recovery. */
  highFrontSideHandlePos?: Vec3;
  highFrontSideQuat?: Quat;
  /** Bat length used for clearance / follow-through geometry. */
  batLengthFt?: number;
  /** Normalized 0..1 hand lift while a pitch is in flight. */
  pitchLift?: number;
}

export interface BatterPoseOutput {
  phase: BatterPhase;
  phaseProgress: number;
  batHandleWorldPos: Vec3;
  batOrientationQuat: Quat;
  torsoYaw: number;
  torsoLean: number;
  hipShift: number;
  handTargets: {
    bottomHand: Vec3;
    topHand: Vec3;
    topHandSlideFt: number;
  };
  armAngles: {
    rightShoulderPitch: number;
    rightElbowBend: number;
    leftShoulderPitch: number;
    leftElbowBend: number;
  };
}

export interface HelmetClearanceInput {
  handle: Vec3;
  barrelDir: Vec3;
  batLengthFt: number;
  batRadiusFt: number;
  helmetCenter: Vec3;
  helmetRadius: number;
  safetyMarginFt: number;
  tipMarginFt: number;
}

export interface HelmetClearanceResult {
  ok: boolean;
  segmentDistanceFt: number;
  closestPoint: Vec3;
  tip: Vec3;
  tipClearanceFt: number;
}

export const DEFAULT_BAT_LENGTH_FT = 2.75;
export const DEFAULT_BAT_RADIUS_FT = 0.095;
export const DEFAULT_CLEARANCE_MARGIN_FT = 0.08;
export const DEFAULT_TIP_MARGIN_FT = 0.12;
export const TOP_HAND_SLIDE_MAX_FT = 0.25;
export const STANCE_TILT_RAD = (12 * Math.PI) / 180;
export const LOAD_TILT_RAD = (16 * Math.PI) / 180;
export const FOLLOW_THROUGH_SWEEP_RAD = 0.55;

const UP: Vec3 = { x: 0, y: 1, z: 0 };

export function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

export function vec3(x: number, y: number, z: number): Vec3 {
  return { x, y, z };
}

export function addVec3(a: Vec3, b: Vec3): Vec3 {
  return { x: a.x + b.x, y: a.y + b.y, z: a.z + b.z };
}

export function subVec3(a: Vec3, b: Vec3): Vec3 {
  return { x: a.x - b.x, y: a.y - b.y, z: a.z - b.z };
}

export function scaleVec3(v: Vec3, s: number): Vec3 {
  return { x: v.x * s, y: v.y * s, z: v.z * s };
}

export function dotVec3(a: Vec3, b: Vec3): number {
  return a.x * b.x + a.y * b.y + a.z * b.z;
}

export function crossVec3(a: Vec3, b: Vec3): Vec3 {
  return {
    x: a.y * b.z - a.z * b.y,
    y: a.z * b.x - a.x * b.z,
    z: a.x * b.y - a.y * b.x,
  };
}

export function lengthVec3(v: Vec3): number {
  return Math.hypot(v.x, v.y, v.z);
}

export function normalizeVec3(v: Vec3): Vec3 {
  const len = lengthVec3(v);
  if (len < 1e-9) return { x: 0, y: 1, z: 0 };
  return { x: v.x / len, y: v.y / len, z: v.z / len };
}

export function lerpVec3(a: Vec3, b: Vec3, t: number): Vec3 {
  return {
    x: a.x + (b.x - a.x) * t,
    y: a.y + (b.y - a.y) * t,
    z: a.z + (b.z - a.z) * t,
  };
}

export function identityQuat(): Quat {
  return { x: 0, y: 0, z: 0, w: 1 };
}

export function normalizeQuat(q: Quat): Quat {
  const len = Math.hypot(q.x, q.y, q.z, q.w);
  if (len < 1e-9) return identityQuat();
  return { x: q.x / len, y: q.y / len, z: q.z / len, w: q.w / len };
}

export function dotQuat(a: Quat, b: Quat): number {
  return a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w;
}

export function negateQuat(q: Quat): Quat {
  return { x: -q.x, y: -q.y, z: -q.z, w: -q.w };
}

export function quatFromUnitVectors(from: Vec3, to: Vec3): Quat {
  const fromN = normalizeVec3(from);
  const toN = normalizeVec3(to);
  const d = clamp(dotVec3(fromN, toN), -1, 1);
  if (d > 0.999999) return identityQuat();
  if (d < -0.999999) {
    // Pick a stable orthogonal axis for the 180-degree edge case.
    let ortho = crossVec3(fromN, { x: 1, y: 0, z: 0 });
    if (lengthVec3(ortho) < 1e-6) ortho = crossVec3(fromN, { x: 0, y: 0, z: 1 });
    const axis = normalizeVec3(ortho);
    return normalizeQuat({ x: axis.x, y: axis.y, z: axis.z, w: 0 });
  }
  const axis = normalizeVec3(crossVec3(fromN, toN));
  const halfAngle = Math.acos(d) / 2;
  const s = Math.sin(halfAngle);
  return normalizeQuat({
    x: axis.x * s,
    y: axis.y * s,
    z: axis.z * s,
    w: Math.cos(halfAngle),
  });
}

export function slerpQuat(qa: Quat, qb: Quat, t: number): Quat {
  const a = normalizeQuat(qa);
  let b = normalizeQuat(qb);
  const amount = clamp(t, 0, 1);
  let dot = dotQuat(a, b);
  if (dot < 0) {
    b = negateQuat(b);
    dot = -dot;
  }
  if (dot > 0.9995) {
    return normalizeQuat({
      x: a.x + (b.x - a.x) * amount,
      y: a.y + (b.y - a.y) * amount,
      z: a.z + (b.z - a.z) * amount,
      w: a.w + (b.w - a.w) * amount,
    });
  }
  const theta0 = Math.acos(clamp(dot, -1, 1));
  const sinTheta0 = Math.sin(theta0);
  const theta = theta0 * amount;
  const s0 = Math.sin(theta0 - theta) / sinTheta0;
  const s1 = Math.sin(theta) / sinTheta0;
  return normalizeQuat({
    x: a.x * s0 + b.x * s1,
    y: a.y * s0 + b.y * s1,
    z: a.z * s0 + b.z * s1,
    w: a.w * s0 + b.w * s1,
  });
}

export function rotateVecByQuat(v: Vec3, q: Quat): Vec3 {
  const qn = normalizeQuat(q);
  const qv: Vec3 = { x: qn.x, y: qn.y, z: qn.z };
  const t = scaleVec3(crossVec3(qv, v), 2);
  return addVec3(addVec3(v, scaleVec3(t, qn.w)), crossVec3(qv, t));
}

export function barrelDirectionFromQuat(q: Quat): Vec3 {
  return normalizeVec3(rotateVecByQuat(UP, q));
}

export function contactBarrelDirection(yaw: number, side: BatterSide): Vec3 {
  const sideSign = side === 'L' ? -1 : 1;
  return normalizeVec3({
    x: sideSign * Math.cos(yaw),
    y: 0,
    z: -Math.sin(yaw),
  });
}

export function easeInCubic(t: number): number {
  const x = clamp(t, 0, 1);
  return x * x * x;
}

export function easeInOutCubic(t: number): number {
  const x = clamp(t, 0, 1);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

export function easeOutCubic(t: number): number {
  const x = clamp(t, 0, 1);
  return 1 - Math.pow(1 - x, 3);
}

function outwardSign(side: BatterSide): number {
  // RHB is placed at -x (left box), so outward away from plate is -x; LHB mirrors.
  return side === 'R' ? -1 : 1;
}

export function stanceBarrelDirection(side: BatterSide): Vec3 {
  const outward = outwardSign(side);
  return normalizeVec3({
    x: outward * Math.sin(STANCE_TILT_RAD),
    y: Math.cos(STANCE_TILT_RAD),
    z: 0,
  });
}

export function evaluateHelmetClearance(input: HelmetClearanceInput): HelmetClearanceResult {
  const { handle, barrelDir, batLengthFt, batRadiusFt, helmetCenter, helmetRadius, safetyMarginFt, tipMarginFt } = input;
  const dir = normalizeVec3(barrelDir);
  const tip = addVec3(handle, scaleVec3(dir, batLengthFt));
  const segment = subVec3(tip, handle);
  const segLenSq = dotVec3(segment, segment);
  const u = segLenSq > 1e-9
    ? clamp(dotVec3(subVec3(helmetCenter, handle), segment) / segLenSq, 0, 1)
    : 0;
  const closestPoint = addVec3(handle, scaleVec3(segment, u));
  const segmentDistanceFt = lengthVec3(subVec3(closestPoint, helmetCenter));
  const tipClearanceFt = tip.y - (helmetCenter.y + helmetRadius);
  const ok =
    segmentDistanceFt >= helmetRadius + batRadiusFt + safetyMarginFt &&
    tip.y > helmetCenter.y + helmetRadius + tipMarginFt;
  return { ok, segmentDistanceFt, closestPoint, tip, tipClearanceFt };
}

/** Raises the idle hand grip above the waist so the arms sit upright instead of pointing down. */
export const STANCE_HANDS_RAISE_FT = 0.85;

/** Subtle idle hand/bat motion before the pitch. */
export const IDLE_HANDS_SWAY_FT = 0.018;

/** Hands lift up and back away from the pitcher during pitch flight. */
export const HANDS_LIFT_HEIGHT_FT = 0.11;
export const HANDS_LIFT_AWAY_FROM_PITCHER_FT = 0.09;

function stanceBaseHandle(stanceHandlePos: Vec3, side: BatterSide, clockSec: number): Vec3 {
  const sway = Math.sin(clockSec * 1.8);
  return {
    x: stanceHandlePos.x + outwardSign(side) * 0.005 * Math.sin(clockSec * 2.1),
    y:
      stanceHandlePos.y +
      STANCE_HANDS_RAISE_FT +
      IDLE_HANDS_SWAY_FT * sway,
    z: stanceHandlePos.z + 0.01 * Math.sin(clockSec * 1.4),
  };
}

function stanceQuat(side: BatterSide): Quat {
  return quatFromUnitVectors(UP, stanceBarrelDirection(side));
}

function contactQuat(contactYaw: number, side: BatterSide): Quat {
  return quatFromUnitVectors(UP, contactBarrelDirection(contactYaw, side));
}

function followThroughEndPose(input: BatterPoseInput): { handle: Vec3; quat: Quat } {
  const side = input.batterSide;
  const dir = contactBarrelDirection(input.contactYaw + FOLLOW_THROUGH_SWEEP_RAD, side);
  return {
    handle: input.aimPivot,
    quat: quatFromUnitVectors(UP, dir),
  };
}

function defaultHighFrontSideWaypoint(input: BatterPoseInput): { handle: Vec3; quat: Quat } {
  const side = input.batterSide;
  const outward = outwardSign(side);
  const handle = {
    x: input.stanceHandlePos.x - outward * 0.28,
    y: input.stanceHandlePos.y + 0.42,
    z: input.stanceHandlePos.z - 0.16,
  };
  const dir = normalizeVec3({
    x: outward * Math.sin((12 * Math.PI) / 180),
    y: Math.cos((12 * Math.PI) / 180),
    z: 0,
  });
  return { handle, quat: quatFromUnitVectors(UP, dir) };
}

function resolveRecoveryWaypoint(input: BatterPoseInput): { handle: Vec3; quat: Quat } {
  if (input.highFrontSideHandlePos && input.highFrontSideQuat) {
    return {
      handle: input.highFrontSideHandlePos,
      quat: normalizeQuat(input.highFrontSideQuat),
    };
  }
  return defaultHighFrontSideWaypoint(input);
}

function armTargetsForSide(
  side: BatterSide,
  bottomHand: Vec3,
  topHand: Vec3,
): { leftTarget: Vec3; rightTarget: Vec3 } {
  if (side === 'R') {
    // Right-handed batter: left hand is the bottom (knob) hand.
    return { leftTarget: bottomHand, rightTarget: topHand };
  }
  // Left-handed batter: right hand is the bottom (knob) hand.
  return { leftTarget: topHand, rightTarget: bottomHand };
}

function calculateArmAngles(
  input: BatterPoseInput,
  handlePos: Vec3,
  bottomHand: Vec3,
  topHand: Vec3,
): BatterPoseOutput['armAngles'] {
  const side = input.batterSide;
  const shoulderCenter: Vec3 = {
    x: input.helmetCenter.x,
    y: input.helmetCenter.y - 0.72,
    z: input.helmetCenter.z,
  };
  // Facing rotation: RHB faces +x, LHB faces -x; shoulder axis is perpendicular.
  const rightAxis: Vec3 = side === 'R' ? { x: 0, y: 0, z: -1 } : { x: 0, y: 0, z: 1 };
  const leftShoulder = addVec3(shoulderCenter, scaleVec3(rightAxis, -0.42));
  const rightShoulder = addVec3(shoulderCenter, scaleVec3(rightAxis, 0.42));
  const targets = armTargetsForSide(side, bottomHand, topHand);
  const upperArmFt = 0.78;
  const forearmFt = 0.72;

  const solveArm = (shoulder: Vec3, hand: Vec3) => {
    const delta = subVec3(hand, shoulder);
    const horizontal = Math.hypot(delta.x, delta.z);
    const reach = lengthVec3(delta);
    const shoulderPitch = Math.atan2(delta.y, Math.max(horizontal, 1e-4));
    const maxReach = upperArmFt + forearmFt - 1e-3;
    const minReach = Math.abs(upperArmFt - forearmFt) + 1e-3;
    const clampedReach = clamp(reach, minReach, maxReach);
    const cosElbow = clamp(
      (upperArmFt * upperArmFt + forearmFt * forearmFt - clampedReach * clampedReach) /
        (2 * upperArmFt * forearmFt),
      -1,
      1,
    );
    const elbowBend = Math.PI - Math.acos(cosElbow);
    return { shoulderPitch, elbowBend };
  };

  const left = solveArm(leftShoulder, targets.leftTarget);
  const right = solveArm(rightShoulder, targets.rightTarget);

  // Keep handle in the signature for future calibration; arm angles derive from hand targets.
  void handlePos;

  return {
    rightShoulderPitch: right.shoulderPitch,
    rightElbowBend: right.elbowBend,
    leftShoulderPitch: left.shoulderPitch,
    leftElbowBend: left.elbowBend,
  };
}

export function solveBatterPose(input: BatterPoseInput): BatterPoseOutput {
  const side = input.batterSide;
  const phase = input.phase;
  const p = clamp(input.phaseProgress, 0, 1);
  const outward = outwardSign(side);
  const sideSign = side === 'R' ? 1 : -1;
  const batLengthFt = input.batLengthFt ?? DEFAULT_BAT_LENGTH_FT;

  const baseStanceHandle = stanceBaseHandle(input.stanceHandlePos, side, input.clockSec);
  const stanceQ = stanceQuat(side);
  const contactQ = contactQuat(input.contactYaw, side);

  let handle = baseStanceHandle;
  let quat = stanceQ;
  let topHandSlideFt = 0;
  let torsoYaw = 0;
  let torsoLean = 0;
  let hipShift = 0;

  if (phase === 'STANCE') {
    // Body stays still; only the hands and bat subtly move before the pitch.
    const lift = clamp(input.pitchLift ?? 0, 0, 1);
    if (lift > 0) {
      handle = addVec3(baseStanceHandle, {
        x: 0,
        y: HANDS_LIFT_HEIGHT_FT * lift,
        z: HANDS_LIFT_AWAY_FROM_PITCHER_FT * lift,
      });
    }
  } else if (phase === 'LOAD') {
    const loadTilt = STANCE_TILT_RAD + (LOAD_TILT_RAD - STANCE_TILT_RAD) * p;
    const loadDir = normalizeVec3({
      x: outward * Math.sin(loadTilt),
      y: Math.cos(loadTilt),
      z: 0,
    });
    handle = addVec3(baseStanceHandle, {
      x: -outward * 0.05 * p,
      y: -0.05 * p,
      z: 0,
    });
    quat = quatFromUnitVectors(UP, loadDir);
    torsoYaw = -sideSign * 0.12 * p;
    torsoLean = 0.03 * p;
    hipShift = -0.05 * p;
  } else if (phase === 'SWING_TRANSITION') {
    const tHandle = easeInCubic(p);
    const tRotRaw = clamp((p - 0.2) / 0.8, 0, 1);
    const tRot = easeInOutCubic(tRotRaw);
    handle = lerpVec3(baseStanceHandle, input.aimPivot, tHandle);
    quat = slerpQuat(stanceQ, contactQ, tRot);
    const travel = lengthVec3(subVec3(baseStanceHandle, input.aimPivot));
    const reachNeed = clamp((travel - 0.75) / 2.5, 0, 1);
    topHandSlideFt = TOP_HAND_SLIDE_MAX_FT * reachNeed * Math.sin(Math.PI * p);
    torsoYaw = -sideSign * 0.12 + sideSign * 0.42 * tRot;
    torsoLean = 0.03 + 0.03 * tRot;
    hipShift = -0.05 + 0.10 * tHandle;
  } else if (phase === 'CONTACT_DWELL') {
    handle = input.aimPivot;
    quat = contactQ;
    torsoYaw = sideSign * 0.30;
    torsoLean = 0.06;
    hipShift = 0.05;
  } else if (phase === 'FOLLOW_THROUGH') {
    const followYaw = input.contactYaw + FOLLOW_THROUGH_SWEEP_RAD * easeOutCubic(p);
    handle = input.aimPivot;
    quat = quatFromUnitVectors(UP, contactBarrelDirection(followYaw, side));
    torsoYaw = sideSign * (0.30 + 0.15 * easeOutCubic(p));
    torsoLean = 0.06;
    hipShift = 0.05 + 0.02 * p;
  } else if (phase === 'RECOVERY') {
    const followEnd = followThroughEndPose(input);
    const waypoint = resolveRecoveryWaypoint(input);
    if (p <= 0.5) {
      const u = p * 2;
      handle = lerpVec3(followEnd.handle, waypoint.handle, easeInOutCubic(u));
      quat = slerpQuat(followEnd.quat, waypoint.quat, easeInOutCubic(u));
    } else {
      const u = (p - 0.5) * 2;
      handle = lerpVec3(waypoint.handle, baseStanceHandle, easeInOutCubic(u));
      quat = slerpQuat(waypoint.quat, stanceQ, easeInOutCubic(u));
    }
    torsoYaw = sideSign * (0.45 * (1 - easeInOutCubic(p)));
    torsoLean = 0.06 * (1 - easeInOutCubic(p));
    hipShift = 0.07 * (1 - easeInOutCubic(p));
  }

  const barrelDir = barrelDirectionFromQuat(quat);
  const bottomHand = handle;
  const topHand = addVec3(handle, scaleVec3(barrelDir, topHandSlideFt));
  const armAngles = calculateArmAngles(input, handle, bottomHand, topHand);

  // Keep bat length in the signature for future clearance/visual extensions.
  void batLengthFt;

  return {
    phase,
    phaseProgress: p,
    batHandleWorldPos: handle,
    batOrientationQuat: normalizeQuat(quat),
    torsoYaw,
    torsoLean,
    hipShift,
    handTargets: {
      bottomHand,
      topHand,
      topHandSlideFt,
    },
    armAngles,
  };
}
