import React, { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import { BaseballMesh } from './BaseballMesh';
import { DEFAULT_BATTED_BALL_RADIUS, type ActiveBattedBallData } from './types';
import { buildTrajectoryCurvePoints } from './battedBallTrajectory';
import { resolvePlayBallPosition, resolvePlayEndTime } from './playTimeline';
import { useGameStore } from '../../store/gameStore';

const TRACE_COLOR = '#ffb347';
const BALL_COLOR = '#ffd166';
const WALL_HIT_COLOR = '#ef4444';
const TOUCHDOWN_COLOR = '#38bdf8';
const LANDING_RING_INNER_RADIUS = 4.5;
const LANDING_RING_OUTER_RADIUS = 6;
const LANDING_RING_Y = 0.15;
const FLOOR_SURFACE_Y = 0.04;
const BATTED_BALL_SPIN_RAD_PER_SEC = 9;
const BATTED_BALL_SPIN_AXIS = new THREE.Vector3(0.35, 1, 0.2).normalize();

export { DEFAULT_BATTED_BALL_RADIUS };

export interface BattedBallVisualizerProps {
  data: ActiveBattedBallData;
  onComplete: () => void;
  ballRadius?: number;
}

/**
 * Ball, static arc, and landing ring for one batted ball.
 *
 * Camera framing lives in `GameCameraDirector`; this component must never
 * touch the camera or two owners will fight over the shot.
 */
export const BattedBallVisualizer = React.memo(function BattedBallVisualizer({
  data,
  onComplete,
  ballRadius = DEFAULT_BATTED_BALL_RADIUS,
}: BattedBallVisualizerProps) {
  const ballRef = useRef<THREE.Group>(null);
  const elapsedRef = useRef(0);
  const completedRef = useRef(false);
  const onCompleteRef = useRef(onComplete);

  useEffect(() => {
    onCompleteRef.current = onComplete;
  }, [onComplete]);

  const points = useMemo(
    () =>
      buildTrajectoryCurvePoints(data.samples, data.hangTime, data.events).map(
        ([x, y, z]) => new THREE.Vector3(x, z + ballRadius + FLOOR_SURFACE_Y, -y),
      ),
    [data.samples, data.hangTime, data.events, ballRadius],
  );

  const eventMarkers = useMemo(() => {
    if (!Array.isArray(data.events) || data.events.length === 0) return [];
    return data.events.filter(
      (evt) => evt.type === 'TOUCHDOWN' || evt.type === 'WALL_HIT',
    );
  }, [data.events]);

  const lineGeometry = useMemo(() => {
    const positions = new Float32Array(points.length * 3);
    points.forEach((point, index) => {
      positions[index * 3] = point.x;
      positions[index * 3 + 1] = point.y;
      positions[index * 3 + 2] = point.z;
    });
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    return geometry;
  }, [points]);

  const lineObject = useMemo(
    () =>
      new THREE.Line(
        lineGeometry,
        new THREE.LineBasicMaterial({
          color: TRACE_COLOR,
          transparent: true,
          opacity: 0.9,
        }),
      ),
    [lineGeometry],
  );

  useEffect(
    () => () => {
      lineGeometry.dispose();
      (lineObject.material as THREE.Material).dispose();
    },
    [lineGeometry, lineObject],
  );

  const playEndTime = useMemo(
    () =>
      resolvePlayEndTime({
        hang_time_s: data.hangTime,
        play_end_time_s: data.playEndTime,
        throws: data.throws,
      }),
    [data.hangTime, data.playEndTime, data.throws],
  );

  useFrame((_state, delta) => {
    const ball = ballRef.current;
    if (!ball || completedRef.current || points.length === 0) return;
    if (useGameStore.getState().isBattedBallPaused) return;

    elapsedRef.current += delta;
    const elapsed = elapsedRef.current;
    const duration = Math.max(playEndTime, data.hangTime, 0.05);
    const placeBall = (time: number) => {
      const position = resolvePlayBallPosition(
        {
          samples: data.samples,
          hangTime: data.hangTime,
          throws: data.throws,
          events: data.events,
        },
        time,
      );
      ball.position.set(
        position[0],
        position[2] + ballRadius + FLOOR_SURFACE_Y,
        -position[1],
      );
    };

    if (elapsed >= duration) {
      placeBall(duration);
      completedRef.current = true;
      onCompleteRef.current();
      return;
    }

    placeBall(elapsed);
    ball.quaternion.setFromAxisAngle(
      BATTED_BALL_SPIN_AXIS,
      elapsed * BATTED_BALL_SPIN_RAD_PER_SEC,
    );
  });

  if (points.length === 0) return null;

  const landing = points[points.length - 1];

  return (
    <>
      <primitive object={lineObject} />
      <group
        ref={ballRef}
        position={[points[0].x, points[0].y, points[0].z]}
      >
        <BaseballMesh
          radius={ballRadius}
          fallback={
            <mesh>
              <sphereGeometry args={[ballRadius, 16, 16]} />
              <meshBasicMaterial color={BALL_COLOR} />
            </mesh>
          }
        />
      </group>
      <mesh
        position={[landing.x, LANDING_RING_Y, landing.z]}
        rotation={[-Math.PI / 2, 0, 0]}
      >
        <ringGeometry
          args={[
            LANDING_RING_INNER_RADIUS,
            LANDING_RING_OUTER_RADIUS,
            32,
          ]}
        />
        <meshBasicMaterial
          color={TRACE_COLOR}
          transparent
          opacity={0.85}
          side={THREE.DoubleSide}
        />
      </mesh>
      {eventMarkers.map((evt, idx) =>
        evt.type === 'WALL_HIT' ? (
          <mesh
            key={`wall-hit-${idx}`}
            position={[evt.p[0], Math.max(0.25, evt.p[2]), -evt.p[1]]}
          >
            <sphereGeometry args={[0.9, 14, 14]} />
            <meshBasicMaterial color={WALL_HIT_COLOR} transparent opacity={0.85} />
          </mesh>
        ) : (
          <mesh
            key={`touchdown-${idx}`}
            position={[evt.p[0], LANDING_RING_Y + 0.02, -evt.p[1]]}
            rotation={[-Math.PI / 2, 0, 0]}
          >
            <ringGeometry args={[1.4, 2.2, 24]} />
            <meshBasicMaterial
              color={TOUCHDOWN_COLOR}
              transparent
              opacity={0.8}
              side={THREE.DoubleSide}
            />
          </mesh>
        ),
      )}
    </>
  );
});
