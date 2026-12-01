import { useEffect, useMemo, useRef, type MutableRefObject } from 'react';
import * as THREE from 'three';
import { Trail } from '@react-three/drei/core/Trail';
import { useFrame } from '@react-three/fiber';

import { pitchPointAt, type PitchPath } from './pitchPath';

interface PitchVisualizerProps {
  pitchId: string;
  release: [number, number, number];
  plate: [number, number, number];
  pfx: [number, number];
  flightTime: number;
  completionDurationS?: number;
  pitchElapsedRef?: MutableRefObject<number>;
  onComplete: () => void;
}

/**
 * One-shot data-driven pitch: release ghost, white ball, and red trail.
 * `pfx` is the scene-space total break in feet from the virtual aim point
 * (horizontal already mirrored for the pitcher's hand). The path is a
 * quadratic break that ends exactly at `plate`. The path math is shared with
 * the backend unified `Bat` solver via `pitchPath.ts`.
 */
export function PitchVisualizer({
  pitchId,
  release,
  plate,
  pfx,
  flightTime,
  completionDurationS,
  pitchElapsedRef,
  onComplete,
}: PitchVisualizerProps) {
  const ballRef = useRef<THREE.Mesh>(null);
  const elapsedRef = useRef(0);
  const completedRef = useRef(false);
  const releaseVec = useMemo(() => new THREE.Vector3(...release), [release]);
  const path = useMemo<PitchPath>(
    () => ({ release, plate, pfx, flightTime }),
    [release, plate, pfx, flightTime],
  );

  useEffect(() => {
    elapsedRef.current = 0;
    completedRef.current = false;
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

    if (elapsedRef.current >= completeAt) {
      completedRef.current = true;
      onComplete();
    }
  });

  return (
    <>
      <mesh position={releaseVec}>
        <sphereGeometry args={[0.2, 16, 16]} />
        <meshBasicMaterial color="#00f0ff" transparent opacity={0.8} />
      </mesh>

      <Trail width={0.2} length={20} color="#ff0044" attenuation={(t) => t * t}>
        <mesh ref={ballRef} position={releaseVec}>
          <sphereGeometry args={[0.12, 16, 16]} />
          <meshStandardMaterial color="#ffffff" roughness={0.4} />
        </mesh>
      </Trail>
    </>
  );
}
