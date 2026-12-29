import { useEffect, useMemo, useRef, type MutableRefObject } from 'react';
import * as THREE from 'three';
import { Trail } from '@react-three/drei/core/Trail';
import { useFrame } from '@react-three/fiber';

import type { PitchAnimation } from '../../types/api';
import { BaseballMesh } from './BaseballMesh';
import {
  DEFAULT_PITCH_SPIN_ANIMATION,
  resolveVisualSpinRadPerSec,
} from './baseballModel';
import { PitchReferenceLine } from './PitchReferenceLine';
import { pitchPointAt, type PitchPath, type PitchPathPoint } from './pitchPath';
import {
  buildZeroBreakPath,
  resolveShadowScale,
} from './pitchTrailGeometry';
import {
  DEFAULT_PITCH_TRAIL_LOOK,
  breakPowerForFamily,
  type PitchTrailLook,
} from './pitchTrailProfile';

interface PitchVisualizerProps {
  pitchId: string;
  release: [number, number, number];
  plate: [number, number, number];
  pfx: [number, number];
  flightTime: number;
  animation?: PitchAnimation | null;
  trail?: PitchTrailLook | null;
  completionDurationS?: number;
  pitchElapsedRef?: MutableRefObject<number>;
  onComplete: () => void;
}

const SHADOW_GROUND_Y = 0.02;
const SHADOW_RADIUS = 0.22;

export function resolveLiveTrailLook(trail?: PitchTrailLook | null): PitchTrailLook {
  return trail ?? DEFAULT_PITCH_TRAIL_LOOK;
}

export function resolveLiveShadowTransform(point: PitchPathPoint): {
  position: [number, number, number];
  scale: [number, number, number];
} {
  const scale = resolveShadowScale(point.y);
  return {
    position: [point.x, SHADOW_GROUND_Y, point.z],
    scale: [scale, 1, scale],
  };
}

/**
 * One-shot data-driven pitch: zero-break reference, ground shadow, release
 * ghost, and a family-colored trail around the spinning ball.
 * `pfx` is the scene-space total break in feet from the virtual aim point
 * (horizontal already mirrored for the pitcher's hand). The path is a
 * power-law break (family-dependent break power) that ends exactly at `plate`.
 * The path math is shared with the backend unified `Bat` solver via
 * `pitchPath.ts`.
 */
export function PitchVisualizer({
  pitchId,
  release,
  plate,
  pfx,
  flightTime,
  animation,
  trail,
  completionDurationS,
  pitchElapsedRef,
  onComplete,
}: PitchVisualizerProps) {
  const ballRef = useRef<THREE.Group>(null);
  const shadowRef = useRef<THREE.Mesh>(null);
  const elapsedRef = useRef(0);
  const completedRef = useRef(false);
  const releaseVec = useMemo(() => new THREE.Vector3(...release), [release]);
  const trailLook = resolveLiveTrailLook(trail);
  const breakPower = breakPowerForFamily(trailLook.family);
  const path = useMemo<PitchPath>(
    () => ({ release, plate, pfx, flightTime, breakPower }),
    [release, plate, pfx, flightTime, breakPower],
  );
  const zeroBreakPath = useMemo(() => buildZeroBreakPath(path), [path]);
  const spinAxis = useMemo(() => {
    const axis = animation?.spin_axis ?? DEFAULT_PITCH_SPIN_ANIMATION.spin_axis;
    return new THREE.Vector3(axis[0], axis[1], axis[2]).normalize();
  }, [animation]);
  const spinRate = useMemo(
    () => resolveVisualSpinRadPerSec(animation ?? DEFAULT_PITCH_SPIN_ANIMATION),
    [animation],
  );
  const shadowGeometry = useMemo(() => {
    const geometry = new THREE.CircleGeometry(SHADOW_RADIUS, 16);
    geometry.rotateX(-Math.PI / 2);
    return geometry;
  }, []);

  useEffect(
    () => () => {
      shadowGeometry.dispose();
    },
    [shadowGeometry],
  );

  useEffect(() => {
    elapsedRef.current = 0;
    completedRef.current = false;
    ballRef.current?.quaternion.identity();
    if (pitchElapsedRef) {
      pitchElapsedRef.current = 0;
    }
  }, [pitchId, pitchElapsedRef]);

  useFrame((_state, delta) => {
    const ball = ballRef.current;
    if (!ball || completedRef.current) return;

    const duration = Math.max(flightTime, 0.01);
    const completeAt = Math.max(duration, completionDurationS ?? duration);
    elapsedRef.current = Math.min(elapsedRef.current + delta, completeAt);
    if (pitchElapsedRef) {
      pitchElapsedRef.current = elapsedRef.current;
    }
    const point = pitchPointAt(elapsedRef.current, path);
    ball.position.set(point.x, point.y, point.z);
    ball.quaternion.setFromAxisAngle(spinAxis, elapsedRef.current * spinRate);

    const shadow = shadowRef.current;
    if (shadow) {
      shadow.position.set(point.x, SHADOW_GROUND_Y, point.z);
      const scale = resolveShadowScale(point.y);
      shadow.scale.set(scale, 1, scale);
    }

    if (elapsedRef.current >= completeAt) {
      completedRef.current = true;
      onComplete();
    }
  });

  const initialShadowScale = resolveShadowScale(release[1]);

  return (
    <>
      <PitchReferenceLine
        path={zeroBreakPath}
        color="#94A3B8"
        opacity={0.2}
        sampleCount={32}
        dashed={false}
      />

      <mesh
        ref={shadowRef}
        geometry={shadowGeometry}
        position={[release[0], SHADOW_GROUND_Y, release[2]]}
        scale={[initialShadowScale, 1, initialShadowScale]}
        frustumCulled={false}
      >
        <meshBasicMaterial
          color="#000000"
          transparent
          opacity={0.35}
          depthWrite={false}
        />
      </mesh>

      <mesh position={releaseVec}>
        <sphereGeometry args={[0.2, 16, 16]} />
        <meshBasicMaterial
          color={trailLook.accentColor}
          transparent
          opacity={0.8}
        />
      </mesh>

      <Trail
        width={trailLook.width}
        length={20}
        color={trailLook.color}
        attenuation={(t) => t * t}
      >
        <group ref={ballRef} position={releaseVec}>
          <BaseballMesh
            radius={0.12}
            fallback={
              <mesh>
                <sphereGeometry args={[0.12, 16, 16]} />
                <meshStandardMaterial color="#ffffff" roughness={0.4} />
              </mesh>
            }
          />
        </group>
      </Trail>
    </>
  );
}
