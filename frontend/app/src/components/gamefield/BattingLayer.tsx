import React, { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import type { BattingLayerProps } from './types';
import type { SwingInputPayload } from '../../types/api';
import {
  CHARGE_MS,
  DEFAULT_BAT_SPEC,
  aimPivot,
  clamp,
  computeCpuBatPose,
  computeHumanTimingOffsetMs,
  swingDurationMs,
  swingYawAt,
  type Vec3,
} from './battingMath';
import { useThree } from './useThree';

const DEFAULT_AIM: Vec3 = { x: 0, y: 2.5, z: 0 };
const UI_TOP_BAND = 0.14;
const UI_BOTTOM_BAND_PX = 170;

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
}: BattingLayerProps) {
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
  const sideSign = resolvedSide === 'L' ? -1 : 1;
  const sections =
    spec.sections.length > 0 ? spec.sections : DEFAULT_BAT_SPEC.sections;

  const batGroupRef = useRef<THREE.Group>(null);
  const reticleRef = useRef<THREE.Mesh>(null);
  const aimRef = useRef<Vec3>({ ...DEFAULT_AIM });

  const pressingRef = useRef(false);
  const pressStartRef = useRef(0);
  const swingStartRef = useRef(0);
  const swingChargeRef = useRef(0);
  const swingPivotRef = useRef<Vec3>(aimPivot(DEFAULT_AIM, spec));
  const swingingRef = useRef(false);
  const pitchStartMsRef = useRef(0);
  const lastFramePerfMsRef = useRef(0);

  // Reset swing state only when a new pitch starts while preserving aim.
  useEffect(() => {
    pressingRef.current = false;
    swingingRef.current = false;
    swingChargeRef.current = 0;
    chargeRef.current = 0;
    const now = performance.now();
    pitchStartMsRef.current = activePitch ? now : 0;
    lastFramePerfMsRef.current = now;
    swingPivotRef.current = aimPivot(aimRef.current, spec);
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

  // Keep pivot aligned with updated BatSpec without resetting in-flight clocks.
  useEffect(() => {
    if (!swingingRef.current) {
      swingPivotRef.current = aimPivot(aimRef.current, spec);
    }
  }, [spec]);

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
      swingPivotRef.current = aimPivot(aimRef.current, spec);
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

  useFrame(() => {
    const now = performance.now();
    lastFramePerfMsRef.current = now;
    let pivot = aimPivot(inputEnabled ? aimRef.current : DEFAULT_AIM, spec);
    let yaw = spec.contact_angle_rad;

    if (swingingRef.current) {
      const durationMs = Math.max(1, swingDurationMs(spec));
      const progress = clamp(
        (now - swingStartRef.current) / durationMs,
        0,
        1,
      );
      yaw = swingYawAt(progress, swingChargeRef.current, spec);
      pivot = swingPivotRef.current;

      if (progress >= 1) {
        swingingRef.current = false;
        chargeRef.current = 0;
      }
    } else if (inputEnabled) {
      if (pressingRef.current) {
        const charge = clamp((now - pressStartRef.current) / CHARGE_MS, 0, 1);
        chargeRef.current = charge;
        yaw = spec.contact_angle_rad - (80 * Math.PI) / 180;
        pivot = aimPivot(aimRef.current, spec);
      }

      if (reticleRef.current) {
        reticleRef.current.position.set(aimRef.current.x, aimRef.current.y, 0.02);
      }
    } else if (activePitch && cpuSwingPlan) {
      const elapsedMs = pitchElapsedRef
        ? pitchElapsedRef.current * 1000
        : now - pitchStartMsRef.current;
      const flightTimeMs = activePitch.flightTime * 1000;
      const cpuPose = computeCpuBatPose(
        elapsedMs,
        flightTimeMs,
        cpuSwingPlan,
        spec,
      );
      pivot = cpuPose.pivot;
      yaw = cpuPose.yaw;
    }

    const group = batGroupRef.current;
    if (group) {
      group.position.set(pivot.x, pivot.y, pivot.z);
      group.rotation.set(0, sideSign * yaw, 0);
    }
  });

  const batVisible =
    pitchPhase === 'IDLE' ||
    pitchPhase === 'IN_FLIGHT' ||
    pitchPhase === 'RESOLVING' ||
    pitchPhase === 'REACTING';
  const initialPivot = aimPivot(DEFAULT_AIM, spec);

  return (
    <>
      <group
        ref={batGroupRef}
        name="bat"
        position={[initialPivot.x, initialPivot.y, initialPivot.z]}
        rotation={[0, sideSign * spec.contact_angle_rad, 0]}
        visible={batVisible}
      >
        {sections.map((section, index) => (
          <mesh
            key={`bat-visual-${index}`}
            position={[sideSign * (section.offset + section.length / 2), 0, 0]}
            rotation={[0, 0, (sideSign * Math.PI) / 2]}
            castShadow={false}
          >
            <cylinderGeometry
              args={[
                section.radiusStart,
                section.radiusEnd,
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
