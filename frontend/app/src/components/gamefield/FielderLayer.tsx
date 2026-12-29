import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

import { FIELDERS, type Fielder } from '../../services/fielders';
import type { ActiveBattedBallData, GameCameraMode } from './types';
import {
  computeAllFielderPositions,
  statcastToScene,
  type FielderRenderState,
} from './fielderKinematics';
import { CatchIndicator } from './CatchIndicator';
import { resolveFielderThrowTarget } from './playTimeline';
import { DEFAULT_TEAM_UNIFORM, type TeamUniform } from './teamUniforms';
import { MetsCap } from './MetsCap';
import { YankeeCap } from './YankeeCap';
import { useGameStore } from '../../store/gameStore';

export const DEFAULT_SHOW_RESPONSIBILITY_RINGS = false;

export const FIELDER_MODEL_SCALE = 0.72;

export const FIELDER_MESH_DIMENSIONS = {
  torso: {
    radiusTop: 0.52,
    radiusBottom: 0.62,
    height: 4.8,
    radialSegments: 10,
    position: [0, 2.4, 0] as [number, number, number],
  },
  head: {
    radius: 0.42,
    widthSegments: 12,
    heightSegments: 12,
    position: [0, 5.18, 0] as [number, number, number],
  },
  visor: {
    size: [0.48, 0.07, 0.34] as [number, number, number],
    position: [0, 5.28, 0.40] as [number, number, number],
    rotation: [0.15, 0, 0] as [number, number, number],
  },
  glove: {
    radius: 0.26,
    widthSegments: 8,
    heightSegments: 8,
    position: [0.58, 2.75, 0.35] as [number, number, number],
  },
} as const;

export function shouldRenderResponsibilityRing(
  showResponsibilityRings: boolean = DEFAULT_SHOW_RESPONSIBILITY_RINGS,
): boolean {
  return Boolean(showResponsibilityRings);
}

export function shouldRenderCatcherMesh(
  activeBattedBall?: ActiveBattedBallData | null,
  cameraMode?: GameCameraMode | null,
): boolean {
  return Boolean(activeBattedBall) && cameraMode !== 'PITCH';
}

export interface FielderLayerProps {
  activeBattedBall?: ActiveBattedBallData | null;
  cameraMode?: GameCameraMode | null;
  showResponsibilityRings?: boolean;
  uniform?: TeamUniform;
}

/**
 * Dynamic defensive alignment, pursuit sprint animation, and catch indicators.
 *
 * Positions are authored in Statcast feet (+y toward center field). The scene
 * uses (x, y, -depth), so a fielder at (x, y) stands at (x, 0, -y).
 * During active batted ball trajectories, fielders sprint along Statcast pursuit paths
 * and display catch indicators upon glove arrival.
 */
export const FielderLayer = React.memo(function FielderLayer({
  activeBattedBall,
  cameraMode = null,
  showResponsibilityRings = DEFAULT_SHOW_RESPONSIBILITY_RINGS,
  uniform = DEFAULT_TEAM_UNIFORM,
}: FielderLayerProps = {}) {
  const elapsedRef = useRef(0);
  const activeBallIdRef = useRef<string | null>(null);
  const atBaselineRef = useRef(true);
  const [showCatch, setShowCatch] = useState(false);
  const activeDefense = useGameStore((s) => s.gameState?.active_defense);
  const fielderSprintSpeedsFps = useMemo(() => {
    const speeds: Record<string, number> = {};
    const fielders = activeDefense?.fielders;
    if (!fielders) return speeds;
    for (const [positionId, fielder] of Object.entries(fielders)) {
      const speed = fielder.sprint_speed_fps;
      if (typeof speed === 'number' && Number.isFinite(speed)) {
        speeds[positionId] = speed;
      }
    }
    return speeds;
  }, [activeDefense]);

  // Map of Three.js group refs for each fielder
  const groupRefs = useRef<Map<string, THREE.Group>>(new Map());

  // Reset animation timer and catch indicator when active ball changes
  useEffect(() => {
    if (activeBattedBall?.id !== activeBallIdRef.current) {
      activeBallIdRef.current = activeBattedBall?.id ?? null;
      elapsedRef.current = 0;
      setShowCatch(false);
      if (activeBattedBall) {
        atBaselineRef.current = false;
      } else {
        for (const fielder of FIELDERS) {
          const group = groupRefs.current.get(fielder.id);
          if (group) {
            group.position.set(fielder.x, 0, -fielder.y);
            group.rotation.y = 0;
          }
        }
        atBaselineRef.current = true;
      }
    }
  }, [activeBattedBall?.id, activeBattedBall]);

  useFrame((_state, delta) => {
    const isPaused = useGameStore.getState().isBattedBallPaused;

    if (activeBattedBall && !isPaused) {
      elapsedRef.current += delta;
      const elapsed = elapsedRef.current;
      const hangTime = Math.max(activeBattedBall.hangTime, 0.05);

      // Trigger catch indicator upon fielder arrival on fielded plays
      if (elapsed >= hangTime && activeBattedBall.fielded) {
        if (!showCatch) {
          setShowCatch(true);
        }
      }

      // Compute kinematic positions for all 8 fielders
      const states = computeAllFielderPositions({
        activeFielderId: activeBattedBall.fielderId,
        activeStartStatcast: activeBattedBall.fielderStart,
        activeTargetStatcast: activeBattedBall.interceptPoint,
        samples: activeBattedBall.samples,
        events: activeBattedBall.events,
        elapsedTime: elapsed,
        totalDuration: hangTime,
        isFielded: activeBattedBall.fielded,
        isGrounder: activeBattedBall.isGrounder,
        chaseSpeedFps: activeBattedBall.chaseSpeedFps,
        fieldingType: activeBattedBall.fieldingType,
        reactionDelaySec: activeBattedBall.reactionDelaySec,
        directionAngleDeg: activeBattedBall.directionAngleDeg,
        fielderSprintSpeedsFps,
      });

      for (const fielder of FIELDERS) {
        const group = groupRefs.current.get(fielder.id);
        const state = states.get(fielder.id);
        if (group && state) {
          group.position.set(state.scenePos[0], state.scenePos[1], state.scenePos[2]);
          const targetHeading =
            state.phase === 'CAMPED_WAITING' || state.phase === 'CATCHING'
              ? 0.0
              : state.headingAngle;
          const angleDiff = Math.atan2(
            Math.sin(targetHeading - group.rotation.y),
            Math.cos(targetHeading - group.rotation.y),
          );
          const rotAlpha =
            state.phase === 'CAMPED_WAITING' || state.phase === 'CATCHING'
              ? Math.min(1.0, delta / 0.18)
              : Math.min(1.0, delta / 0.08);
          group.rotation.y += angleDiff * rotAlpha;
        }
      }

      if (Array.isArray(activeBattedBall.throws) && activeBattedBall.throws.length > 0) {
        for (const fielder of FIELDERS) {
          const targetInfo = resolveFielderThrowTarget(fielder.id, activeBattedBall.throws);
          if (!targetInfo || elapsed < targetInfo.throwStartTime) continue;
          const group = groupRefs.current.get(fielder.id);
          if (!group) continue;
          const state = states.get(fielder.id);
          const startPos = state ? state.scenePos : ([fielder.x, 0, -fielder.y] as [number, number, number]);
          const targetScene = statcastToScene(targetInfo.target[0], targetInfo.target[1], 0);
          const span = Math.max(0.05, targetInfo.arrivalTime - targetInfo.throwStartTime);
          const alpha = Math.min(1, Math.max(0, (elapsed - targetInfo.throwStartTime) / span));
          group.position.set(
            startPos[0] + (targetScene[0] - startPos[0]) * alpha,
            startPos[1] + (targetScene[1] - startPos[1]) * alpha,
            startPos[2] + (targetScene[2] - startPos[2]) * alpha,
          );
          const heading = Math.atan2(
            -(targetScene[0] - startPos[0]),
            -(targetScene[2] - startPos[2]),
          );
          group.rotation.y = heading;
        }
      }
    } else if (!activeBattedBall && !atBaselineRef.current) {
      // Cut immediately back to baseline stations without per-frame lerping
      if (showCatch) {
        setShowCatch(false);
      }
      for (const fielder of FIELDERS) {
        const group = groupRefs.current.get(fielder.id);
        if (group) {
          group.position.set(fielder.x, 0, -fielder.y);
          group.rotation.y = 0;
        }
      }
      atBaselineRef.current = true;
    }
  });

  // Calculate catch indicator scene position
  const catchPos: [number, number, number] | null =
    activeBattedBall?.fielded && showCatch && activeBattedBall?.interceptPoint
      ? statcastToScene(
          activeBattedBall.interceptPoint[0],
          activeBattedBall.interceptPoint[1],
          0.0,
        )
      : null;

  const primitiveVisor = (
    <mesh
      position={FIELDER_MESH_DIMENSIONS.visor.position}
      rotation={FIELDER_MESH_DIMENSIONS.visor.rotation}
      castShadow={false}
    >
      <boxGeometry args={[...FIELDER_MESH_DIMENSIONS.visor.size]} />
      <meshStandardMaterial color={uniform.helmet} roughness={0.5} />
    </mesh>
  );
  const headFit = {
    radius: FIELDER_MESH_DIMENSIONS.head.radius,
    position: FIELDER_MESH_DIMENSIONS.head.position,
  };

  return (
    <group>
      {FIELDERS.map((fielder) => (
        <group
          key={fielder.id}
          ref={(el) => {
            if (el) {
              groupRefs.current.set(fielder.id, el);
            } else {
              groupRefs.current.delete(fielder.id);
            }
          }}
          position={[fielder.x, 0, -fielder.y]}
          visible={fielder.id !== 'C' || shouldRenderCatcherMesh(activeBattedBall, cameraMode)}
        >
          <group scale={FIELDER_MODEL_SCALE}>
            {/* Fielder body torso */}
            <mesh position={FIELDER_MESH_DIMENSIONS.torso.position} castShadow={false}>
              <cylinderGeometry
                args={[
                  FIELDER_MESH_DIMENSIONS.torso.radiusTop,
                  FIELDER_MESH_DIMENSIONS.torso.radiusBottom,
                  FIELDER_MESH_DIMENSIONS.torso.height,
                  FIELDER_MESH_DIMENSIONS.torso.radialSegments,
                ]}
              />
              <meshStandardMaterial color={uniform.jersey} roughness={0.7} />
            </mesh>

            {/* Fielder head */}
            <mesh position={FIELDER_MESH_DIMENSIONS.head.position} castShadow={false}>
              <sphereGeometry
                args={[
                  FIELDER_MESH_DIMENSIONS.head.radius,
                  FIELDER_MESH_DIMENSIONS.head.widthSegments,
                  FIELDER_MESH_DIMENSIONS.head.heightSegments,
                ]}
              />
              <meshStandardMaterial color="#E2E8F0" roughness={0.6} />
            </mesh>

            {/* Team cap GLB (primitive visor remains as fallback/other teams) */}
            {uniform.id === 'YANKEES' ? (
              <YankeeCap
                head={headFit}
                fallback={primitiveVisor}
              />
            ) : uniform.id === 'METS' ? (
              <MetsCap
                head={headFit}
                fallback={primitiveVisor}
              />
            ) : (
              primitiveVisor
            )}

            {/* Glove on left arm pointing forward */}
            <mesh position={FIELDER_MESH_DIMENSIONS.glove.position} castShadow={false}>
              <sphereGeometry
                args={[
                  FIELDER_MESH_DIMENSIONS.glove.radius,
                  FIELDER_MESH_DIMENSIONS.glove.widthSegments,
                  FIELDER_MESH_DIMENSIONS.glove.heightSegments,
                ]}
              />
              <meshStandardMaterial color="#92400E" roughness={0.8} />
            </mesh>
          </group>

          {/* Opt-in static reach circle on grass */}
          {shouldRenderResponsibilityRing(showResponsibilityRings) && (
            <mesh
              position={[0, 0.08, 0]}
              rotation={[-Math.PI / 2, 0, 0]}
              renderOrder={1}
            >
              <ringGeometry args={[fielder.responsibility_radius - 0.6, fielder.responsibility_radius, 48]} />
              <meshBasicMaterial
                color="#67E8F9"
                transparent
                opacity={0.12}
                depthWrite={false}
                side={THREE.DoubleSide}
              />
            </mesh>
          )}
        </group>
      ))}

      {/* Dynamic catch indicator at arrival point */}
      {catchPos && (
        <CatchIndicator
          position={catchPos}
          fieldingType={activeBattedBall?.fieldingType}
        />
      )}
    </group>
  );
});
