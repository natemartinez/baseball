import React, { useEffect, useMemo, useRef } from 'react';
import type { MutableRefObject } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import type { BattingLayerProps } from './types';
import type { PlayerRigHandle } from './BatterModel';
import type { PlayerActorRole } from './playerActorModel';
import type { TeamUniform } from './teamUniforms';
import type { SwingInputPayload } from '../../types/api';
import {
  CHARGE_MS,
  DEFAULT_BAT_SPEC,
  aimPivot,
  clamp,
  computeHumanTimingOffsetMs,
  type Vec3,
} from './battingMath';
import { BaseballBat } from './BaseballBat';
import {
  resolveBatterHelmetCenter,
  resolveBatterHelmetRadius,
  resolveBatterPlacement,
  resolveBatterStanceHandle,
} from './batterPlacement';
import { solveBatterPose, type BatterPhase } from './batterPose';
import { useThree } from './useThree';

const DEFAULT_AIM: Vec3 = { x: 0, y: 2.5, z: 0 };
const UI_TOP_BAND = 0.14;
const UI_BOTTOM_BAND_PX = 170;
const RECOVERY_DURATION_MS = 350;
const CPU_LOAD_LEAD_MS = 140;

/**
 * Unified Rapier-free 3D bat layer for both `BATTING` (interactive human
 * aiming/swinging) and `PITCHING` (CPU swing playback) modes.
 *
 * Physics contact is resolved deterministically on the backend; this component
 * renders the tapered bat mesh, tracks human swing inputs in `BATTING` mode,
 * and animates `cpuSwingPlan` in `PITCHING` mode.
 */
export function BattingLayer({
  activePitch,
  pitchPhase,
  inputEnabled,
  chargeRef,
  pitchElapsedRef,
  batSpec,
  batterSide,
  cpuSwingPlan,
  onSwingSubmit,
  showBat = true,
  uniform,
  batterRigRef,
  batterRoleRef,
}: BattingLayerProps & {
  uniform?: TeamUniform;
  batterRigRef?: MutableRefObject<PlayerRigHandle | null>;
  batterRoleRef?: MutableRefObject<PlayerActorRole>;
}) {
  const camera = useThree((state) => state.camera);
  const gl = useThree((state) => state.gl);

  const baseSpec = batSpec ?? DEFAULT_BAT_SPEC;
  const resolvedSide = batterSide ?? baseSpec.batter_side;
  const spec = useMemo(
    () =>
      baseSpec.batter_side === resolvedSide
        ? baseSpec
        : { ...baseSpec, batter_side: resolvedSide },
    [baseSpec, resolvedSide],
  );
  const sections =
    spec.sections.length > 0 ? spec.sections : DEFAULT_BAT_SPEC.sections;
  const placement = useMemo(
    () => resolveBatterPlacement(resolvedSide),
    [resolvedSide],
  );
  const stanceHandlePos = useMemo(
    () => resolveBatterStanceHandle(placement),
    [placement],
  );
  const helmetCenter = useMemo(
    () => resolveBatterHelmetCenter(placement),
    [placement],
  );
  const helmetRadius = useMemo(() => resolveBatterHelmetRadius(), []);
  const initialPose = useMemo(
    () =>
      solveBatterPose({
        batterSide: resolvedSide,
        phase: 'STANCE',
        phaseProgress: 0,
        clockSec: 0,
        stanceHandlePos,
        helmetCenter,
        helmetRadius,
        aimPivot: aimPivot(DEFAULT_AIM, spec),
        contactYaw: spec.contact_angle_rad,
        batLengthFt: spec.bat_length_ft,
      }),
    [resolvedSide, stanceHandlePos, helmetCenter, helmetRadius, spec],
  );
  const initialQuaternion = useMemo(
    () =>
      new THREE.Quaternion(
        initialPose.batOrientationQuat.x,
        initialPose.batOrientationQuat.y,
        initialPose.batOrientationQuat.z,
        initialPose.batOrientationQuat.w,
      ),
    [initialPose],
  );

  const batGroupRef = useRef<THREE.Group>(null);
  const reticleRef = useRef<THREE.Mesh>(null);
  const aimRef = useRef<Vec3>({ ...DEFAULT_AIM });

  const pressingRef = useRef(false);
  const pressStartRef = useRef(0);
  const swingStartRef = useRef(0);
  const swingChargeRef = useRef(0);
  const swingingRef = useRef(false);
  const pitchStartMsRef = useRef(0);
  const lastFramePerfMsRef = useRef(0);
  const recoveryStartRef = useRef<number | null>(null);
  const cpuSwingRunningRef = useRef(false);
  const pitchLiftRef = useRef(0);

  // Reset swing state only when a new pitch starts while preserving aim.
  useEffect(() => {
    pressingRef.current = false;
    swingingRef.current = false;
    swingChargeRef.current = 0;
    chargeRef.current = 0;
    recoveryStartRef.current = null;
    cpuSwingRunningRef.current = false;
    pitchLiftRef.current = 0;
    const now = performance.now();
    pitchStartMsRef.current = activePitch ? now : 0;
    lastFramePerfMsRef.current = now;
  }, [activePitch?.id, chargeRef]);

  // Cancel any in-progress pointer press once the pitch is no longer in flight or input disables.
  useEffect(() => {
    if (!inputEnabled || pitchPhase !== 'IN_FLIGHT') {
      pressingRef.current = false;
      if (!swingingRef.current) {
        chargeRef.current = 0;
      }
    }
  }, [inputEnabled, pitchPhase, chargeRef]);

  // Attach window pointer listeners only in interactive BATTING mode.
  useEffect(() => {
    if (!inputEnabled || typeof window === 'undefined') return;

    const raycaster = new THREE.Raycaster();
    const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
    const hit = new THREE.Vector3();
    const ndc = new THREE.Vector2();

    const isUiBand = (clientY: number): boolean => {
      const rect = gl.domElement.getBoundingClientRect();
      if (rect.height <= 0) return true;
      return (
        clientY < rect.top + rect.height * UI_TOP_BAND ||
        clientY > rect.top + rect.height - UI_BOTTOM_BAND_PX
      );
    };

    const updateAim = (event: PointerEvent): void => {
      const rect = gl.domElement.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;

      ndc.set(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      raycaster.setFromCamera(ndc, camera);
      if (raycaster.ray.intersectPlane(plane, hit)) {
        aimRef.current = {
          x: clamp(hit.x, -3.5, 3.5),
          y: clamp(hit.y, 1.0, 4.6),
          z: 0,
        };
      }
    };

    const onMove = (event: PointerEvent) => {
      if (isUiBand(event.clientY)) return;
      updateAim(event);
    };

    const onDown = (event: PointerEvent) => {
      if (pitchPhase !== 'IN_FLIGHT') return;
      if (isUiBand(event.clientY)) return;
      if (pressingRef.current || swingingRef.current) return;

      updateAim(event);
      pressingRef.current = true;
      recoveryStartRef.current = null;
      pressStartRef.current = performance.now();
      chargeRef.current = 0;
    };

    const release = () => {
      if (!pressingRef.current) return;
      pressingRef.current = false;

      const now = performance.now();
      const charge = clamp((now - pressStartRef.current) / CHARGE_MS, 0, 1);
      swingStartRef.current = now;
      swingChargeRef.current = charge;
      chargeRef.current = charge;
      swingingRef.current = true;

      const flightTimeMs = (activePitch?.flightTime ?? 0.4) * 1000;
      const swingStartElapsedMs = pitchElapsedRef
        ? pitchElapsedRef.current * 1000 +
          clamp(now - lastFramePerfMsRef.current, 0, 50)
        : now - pitchStartMsRef.current;
      const timing_offset_ms = computeHumanTimingOffsetMs(
        swingStartElapsedMs,
        0,
        flightTimeMs,
        spec,
      );
      const payload: SwingInputPayload = {
        aim_x: aimRef.current.x,
        aim_y: aimRef.current.y,
        timing_offset_ms,
        charge,
      };
      onSwingSubmit?.(payload);
    };

    const onUp = () => release();
    const onCancel = () => release();

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerdown', onDown);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerdown', onDown);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
    };
  }, [
    inputEnabled,
    pitchPhase,
    camera,
    gl,
    chargeRef,
    pitchElapsedRef,
    activePitch,
    spec,
    onSwingSubmit,
  ]);

  useFrame((_state, delta) => {
    const now = performance.now();
    lastFramePerfMsRef.current = now;
    const frameDelta = clamp(delta, 0, 0.05);

    const sweepMs = spec.sweep_s * 1000;
    const dwellMs = spec.dwell_s * 1000;
    const followMs = spec.follow_s * 1000;
    const totalMs = Math.max(1, sweepMs + dwellMs + followMs);

    let swingElapsedMs: number | null = null;
    let loadProgress: number | null = null;
    let recoveryStartedThisFrame = false;

    if (inputEnabled && swingingRef.current) {
      const elapsed = now - swingStartRef.current;
      if (elapsed >= totalMs) {
        swingingRef.current = false;
        chargeRef.current = 0;
        recoveryStartedThisFrame = true;
      } else {
        swingElapsedMs = Math.max(0, elapsed);
      }
    }

    if (!inputEnabled && activePitch && cpuSwingPlan) {
      const elapsedMs = pitchElapsedRef
        ? pitchElapsedRef.current * 1000
        : now - pitchStartMsRef.current;
      const flightTimeMs = activePitch.flightTime * 1000;
      if (cpuSwingPlan.should_swing) {
        const swingStartMs =
          flightTimeMs +
          (cpuSwingPlan.timing_offset_ms ?? 0) -
          (sweepMs + dwellMs / 2);
        const delta = elapsedMs - swingStartMs;
        if (delta >= 0 && delta < totalMs) {
          swingElapsedMs = delta;
          cpuSwingRunningRef.current = true;
        } else if (delta >= totalMs) {
          if (cpuSwingRunningRef.current) {
            cpuSwingRunningRef.current = false;
            recoveryStartedThisFrame = true;
          }
        } else if (delta > -CPU_LOAD_LEAD_MS) {
          loadProgress = clamp(1 - -delta / CPU_LOAD_LEAD_MS, 0, 1);
        }
      } else if (cpuSwingRunningRef.current) {
        cpuSwingRunningRef.current = false;
        recoveryStartedThisFrame = true;
      }
    }

    if (recoveryStartedThisFrame) {
      recoveryStartRef.current = now;
    }

    let phase: BatterPhase = 'STANCE';
    let progress = 0;
    if (swingElapsedMs != null) {
      if (swingElapsedMs < sweepMs) {
        phase = 'SWING_TRANSITION';
        progress = swingElapsedMs / Math.max(1, sweepMs);
      } else if (swingElapsedMs < sweepMs + dwellMs) {
        phase = 'CONTACT_DWELL';
        progress = (swingElapsedMs - sweepMs) / Math.max(1, dwellMs);
      } else {
        phase = 'FOLLOW_THROUGH';
        progress = clamp(
          (swingElapsedMs - sweepMs - dwellMs) / Math.max(1, followMs),
          0,
          1,
        );
      }
    } else if (inputEnabled && pressingRef.current) {
      phase = 'LOAD';
      progress = clamp((now - pressStartRef.current) / CHARGE_MS, 0, 1);
      chargeRef.current = progress;
    } else if (loadProgress != null) {
      phase = 'LOAD';
      progress = loadProgress;
    } else if (recoveryStartRef.current != null) {
      const recoveryProgress =
        (now - recoveryStartRef.current) / RECOVERY_DURATION_MS;
      if (recoveryProgress < 1) {
        phase = 'RECOVERY';
        progress = recoveryProgress;
      } else {
        recoveryStartRef.current = null;
      }
    }

    if (inputEnabled && reticleRef.current) {
      reticleRef.current.position.set(aimRef.current.x, aimRef.current.y, 0.02);
    }

    const aimTarget: Vec3 = inputEnabled
      ? aimRef.current
      : cpuSwingPlan
        ? { x: cpuSwingPlan.aim_x, y: cpuSwingPlan.aim_y, z: 0 }
        : DEFAULT_AIM;
    const contactPivot = aimPivot(aimTarget, spec);
    const inPitchFlight =
      Boolean(activePitch) &&
      pitchPhase === 'IN_FLIGHT' &&
      swingElapsedMs == null &&
      loadProgress == null &&
      !(inputEnabled && pressingRef.current);
    const liftTarget = inPitchFlight ? 1 : 0;
    pitchLiftRef.current +=
      (liftTarget - pitchLiftRef.current) * Math.min(1, frameDelta * 10);

    const pose = solveBatterPose({
      batterSide: resolvedSide,
      phase,
      phaseProgress: progress,
      clockSec: now / 1000,
      stanceHandlePos,
      helmetCenter,
      helmetRadius,
      aimPivot: contactPivot,
      contactYaw: spec.contact_angle_rad,
      batLengthFt: spec.bat_length_ft,
      pitchLift: pitchLiftRef.current,
    });
    const batterActive = !batterRoleRef || batterRoleRef.current === 'BATTER';
    if (batterActive && batterRigRef?.current) {
      batterRigRef.current.applyBatterPose(pose);
    }

    const group = batGroupRef.current;
    if (group) {
      group.visible = batVisible && batterActive;
      group.position.set(
        pose.batHandleWorldPos.x,
        pose.batHandleWorldPos.y,
        pose.batHandleWorldPos.z,
      );
      const q = pose.batOrientationQuat;
      group.quaternion.set(q.x, q.y, q.z, q.w);
    }
  });

  const batVisible =
    showBat &&
    (pitchPhase === 'IDLE' ||
      pitchPhase === 'IN_FLIGHT' ||
      pitchPhase === 'RESOLVING' ||
      pitchPhase === 'REACTING');

  return (
    <>
      <group
        ref={batGroupRef}
        name="bat"
        position={[
          initialPose.batHandleWorldPos.x,
          initialPose.batHandleWorldPos.y,
          initialPose.batHandleWorldPos.z,
        ]}
        quaternion={initialQuaternion}
        visible={batVisible && (batterRoleRef?.current ?? 'BATTER') === 'BATTER'}
      >
        <BaseballBat
          lengthFt={spec.bat_length_ft}
          fallback={
            <>
              {sections.map((section, index) => (
                <mesh
                  key={`bat-visual-${index}`}
                  position={[0, section.offset + section.length / 2, 0]}
                  castShadow={false}
                >
                  <cylinderGeometry
                    args={[
                      section.radiusEnd,
                      section.radiusStart,
                      section.length,
                      12,
                    ]}
                  />
                  <meshStandardMaterial
                    color="#D9A066"
                    roughness={0.62}
                    emissive="#3B2413"
                    emissiveIntensity={0.12}
                  />
                </mesh>
              ))}
            </>
          }
        />
      </group>

      {inputEnabled && (
        <mesh ref={reticleRef} position={[DEFAULT_AIM.x, DEFAULT_AIM.y, 0.02]}>
          <ringGeometry args={[0.1, 0.14, 24]} />
          <meshBasicMaterial color="#67E8F9" transparent opacity={0.85} />
        </mesh>
      )}
    </>
  );
}
