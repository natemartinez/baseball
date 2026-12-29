import React, { forwardRef, useEffect, useImperativeHandle, useMemo, useRef } from 'react';
import * as THREE from 'three';

import {
  BATTER_COLORS,
  BATTER_MESH_DIMENSIONS,
  BATTER_MODEL_SCALE,
  batterLocalToWorld,
  resolveBatterHeadLocalYaw,
  resolveBatterPlacement,
  resolveBatterStanceHandle,
  type BatterPlacement,
  type BatterSide,
} from './batterPlacement';
import type { BatterPoseOutput } from './batterPose';
import type { PlayerActorRole } from './playerActorModel';
import { DEFAULT_TEAM_UNIFORM, type TeamUniform } from './teamUniforms';
import { MetsCap } from './MetsCap';
import { YankeeCap } from './YankeeCap';

export interface BatterModelProps {
  batterSide?: BatterSide | null;
  uniform?: TeamUniform;
  initialRole?: PlayerActorRole;
  initialVisible?: boolean;
}

export interface RunnerPoseInput {
  clockSec: number;
  cadence?: number;
  stride?: number;
  forwardLean?: number;
}

export interface PlayerRigHandle {
  /** Backward-compatible alias for applyBatterPose. */
  applyPose(pose: BatterPoseOutput): void;
  applyBatterPose(pose: BatterPoseOutput): void;
  applyRunnerPose(pose: RunnerPoseInput): void;
  setRootPosition(position: [number, number, number]): void;
  setRootHeading(headingRad: number): void;
  getRootPosition(): [number, number, number];
  getRootHeading(): number;
  setRole(role: PlayerActorRole): void;
  setVisible(visible: boolean): void;
}

export type BatterModelHandle = PlayerRigHandle;

const UP = new THREE.Vector3(0, 1, 0);

interface ArmTransform {
  midpoint: [number, number, number];
  length: number;
  quaternion: [number, number, number, number];
}

function computeArmTransform(
  from: { x: number; y: number; z: number },
  to: { x: number; y: number; z: number },
): ArmTransform {
  const fromV = new THREE.Vector3(from.x, from.y, from.z);
  const toV = new THREE.Vector3(to.x, to.y, to.z);
  const direction = toV.clone().sub(fromV);
  const length = direction.length();
  const midpoint = fromV.clone().add(toV).multiplyScalar(0.5);
  const quaternion = new THREE.Quaternion().setFromUnitVectors(
    UP,
    direction.lengthSq() > 1e-9 ? direction.normalize() : UP,
  );
  return {
    midpoint: [midpoint.x, midpoint.y, midpoint.z],
    length,
    quaternion: [quaternion.x, quaternion.y, quaternion.z, quaternion.w],
  };
}

function handTargetsForSide(
  side: BatterSide,
  bottomHand: { x: number; y: number; z: number },
  topHand: { x: number; y: number; z: number },
): { left: { x: number; y: number; z: number }; right: { x: number; y: number; z: number } } {
  if (side === 'R') {
    return { left: bottomHand, right: topHand };
  }
  return { left: topHand, right: bottomHand };
}

function initialHandWorlds(placement: BatterPlacement, side: BatterSide) {
  const bottom = resolveBatterStanceHandle(placement);
  const top = batterLocalToWorld(placement, placement.handPositions[1]);
  return handTargetsForSide(side, bottom, top);
}

/**
 * Primitive player rig. The same mounted hierarchy acts as either a batter
 * (stance/swing pose at the plate) or a runner (root motion + locomotion pose).
 * Roles only change which imperative pose/root methods the controller calls;
 * no geometry or child component is mounted/unmounted on a role switch.
 */
export const PlayerRig = React.memo(
  forwardRef<PlayerRigHandle, BatterModelProps>(function PlayerRig(
    {
      batterSide,
      uniform = DEFAULT_TEAM_UNIFORM,
      initialRole = 'BATTER',
      initialVisible = true,
    },
    ref,
  ) {
    const resolvedSide: BatterSide = batterSide === 'L' ? 'L' : 'R';
    const placement = resolveBatterPlacement(resolvedSide);
    const { torso, head, neck, helmet, visor, arm, hand, shoulders } =
      BATTER_MESH_DIMENSIONS;
    const rootRef = useRef<THREE.Group>(null);
    const placementRef = useRef<THREE.Group>(null);
    const bodyPoseRef = useRef<THREE.Group>(null);
    const headPivotRef = useRef<THREE.Group>(null);
    const armRefs = useRef<Array<THREE.Mesh | null>>([null, null]);
    const handRefs = useRef<Array<THREE.Mesh | null>>([null, null]);
    const roleRef = useRef<PlayerActorRole>(initialRole);
    const clockRef = useRef(0);

    useEffect(() => {
      const root = rootRef.current;
      if (root) root.visible = initialVisible;
      roleRef.current = initialRole;
    }, []);

    const initialHands = useMemo(
      () => initialHandWorlds(placement, resolvedSide),
      [placement, resolvedSide],
    );
    const shoulderWorlds = useMemo(
      () => [
        batterLocalToWorld(placement, shoulders[0]),
        batterLocalToWorld(placement, shoulders[1]),
      ],
      [placement, shoulders],
    );
    const runnerShoulders = useMemo(
      () => [
        {
          x: shoulders[0][0] * BATTER_MODEL_SCALE,
          y: shoulders[0][1] * BATTER_MODEL_SCALE,
          z: shoulders[0][2] * BATTER_MODEL_SCALE,
        },
        {
          x: shoulders[1][0] * BATTER_MODEL_SCALE,
          y: shoulders[1][1] * BATTER_MODEL_SCALE,
          z: shoulders[1][2] * BATTER_MODEL_SCALE,
        },
      ],
      [shoulders],
    );
    const initialArms = useMemo(
      () => [
        computeArmTransform(shoulderWorlds[0], initialHands.left),
        computeArmTransform(shoulderWorlds[1], initialHands.right),
      ],
      [shoulderWorlds, initialHands],
    );

    const scratch = useMemo(
      () => ({
        from: new THREE.Vector3(),
        to: new THREE.Vector3(),
        dir: new THREE.Vector3(),
        mid: new THREE.Vector3(),
        quat: new THREE.Quaternion(),
      }),
      [],
    );

    const resetPlacementForRole = (role: PlayerActorRole) => {
      const placementGroup = placementRef.current;
      const body = bodyPoseRef.current;
      if (role === 'RUNNER') {
        if (placementGroup) {
          placementGroup.position.set(0, 0, 0);
          placementGroup.rotation.set(0, 0, 0);
        }
        if (body) {
          body.rotation.set(0.08, 0, 0);
          body.position.set(0, 0, 0);
        }
      } else {
        if (placementGroup) {
          placementGroup.position.set(
            placement.position[0],
            placement.position[1],
            placement.position[2],
          );
          placementGroup.rotation.set(0, placement.rotationY, 0);
        }
      }
    };

    const applyArmTargets = (
      leftTarget: { x: number; y: number; z: number },
      rightTarget: { x: number; y: number; z: number },
      shoulderTargets: Array<{ x: number; y: number; z: number }>,
    ) => {
      const targetsArray = [leftTarget, rightTarget];
      for (let index = 0; index < 2; index += 1) {
        const shoulder = shoulderTargets[index];
        const handTarget = targetsArray[index];
        const armMesh = armRefs.current[index];
        const handMesh = handRefs.current[index];
        if (armMesh) {
          scratch.from.set(shoulder.x, shoulder.y, shoulder.z);
          scratch.to.set(handTarget.x, handTarget.y, handTarget.z);
          scratch.dir.copy(scratch.to).sub(scratch.from);
          const length = scratch.dir.length();
          scratch.mid.copy(scratch.from).add(scratch.to).multiplyScalar(0.5);
          scratch.quat.setFromUnitVectors(
            UP,
            scratch.dir.lengthSq() > 1e-9 ? scratch.dir.normalize() : UP,
          );
          armMesh.position.set(scratch.mid.x, scratch.mid.y, scratch.mid.z);
          armMesh.quaternion.set(
            scratch.quat.x,
            scratch.quat.y,
            scratch.quat.z,
            scratch.quat.w,
          );
          armMesh.scale.set(1, length, 1);
        }
        if (handMesh) {
          handMesh.position.set(handTarget.x, handTarget.y, handTarget.z);
        }
      }
    };

    useImperativeHandle(
      ref,
      () => ({
        applyPose(pose: BatterPoseOutput) {
          this.applyBatterPose(pose);
        },
        applyBatterPose(pose: BatterPoseOutput) {
          roleRef.current = 'BATTER';
          const root = rootRef.current;
          if (root) root.visible = true;
          resetPlacementForRole('BATTER');
          const body = bodyPoseRef.current;
          if (body) {
            body.rotation.set(pose.torsoLean, pose.torsoYaw, 0);
            body.position.set(0, 0, pose.hipShift / BATTER_MODEL_SCALE);
          }
          const headPivot = headPivotRef.current;
          if (headPivot) {
            headPivot.rotation.y = resolveBatterHeadLocalYaw(
              placement,
              pose.torsoYaw,
            );
          }
          const targets = handTargetsForSide(
            resolvedSide,
            pose.handTargets.bottomHand,
            pose.handTargets.topHand,
          );
          applyArmTargets(targets.left, targets.right, shoulderWorlds);
        },
        applyRunnerPose(pose: RunnerPoseInput) {
          if (roleRef.current !== 'RUNNER') {
            roleRef.current = 'RUNNER';
            resetPlacementForRole('RUNNER');
          }
          const root = rootRef.current;
          if (root) root.visible = true;
          const body = bodyPoseRef.current;
          if (body) {
            const lean = pose.forwardLean ?? 0.1;
            const bob = Math.sin(pose.clockSec * 12) * 0.03;
            body.rotation.set(lean, 0, 0);
            body.position.set(0, bob, 0);
          }
          const headPivot = headPivotRef.current;
          if (headPivot) headPivot.rotation.y = 0;
          const cadence = pose.cadence ?? 9.0;
          const stride = pose.stride ?? 1.0;
          const phase = pose.clockSec * cadence;
          clockRef.current = pose.clockSec;
          const swing = Math.sin(phase) * 0.42 * stride;
          const leftZ = 0.45 * stride * swing;
          const rightZ = -0.45 * stride * swing;
          const leftY = runnerShoulders[0].y - 0.35 + Math.max(0, swing) * 0.28;
          const rightY = runnerShoulders[1].y - 0.35 + Math.max(0, -swing) * 0.28;
          applyArmTargets(
            { x: -0.36, y: leftY, z: leftZ },
            { x: 0.36, y: rightY, z: rightZ },
            runnerShoulders,
          );
        },
        setRootPosition(position: [number, number, number]) {
          const root = rootRef.current;
          if (root) root.position.set(position[0], position[1], position[2]);
        },
        setRootHeading(headingRad: number) {
          const root = rootRef.current;
          if (root) root.rotation.y = headingRad;
        },
        getRootPosition() {
          const root = rootRef.current;
          return root ? [root.position.x, root.position.y, root.position.z] : [0, 0, 0];
        },
        getRootHeading() {
          const root = rootRef.current;
          return root ? root.rotation.y : 0;
        },
        setRole(role: PlayerActorRole) {
          roleRef.current = role;
          const root = rootRef.current;
          if (!root) return;
          if (role === 'INACTIVE') {
            root.visible = false;
            return;
          }
          root.visible = true;
          resetPlacementForRole(role);
          if (role === 'RUNNER' && bodyPoseRef.current) {
            bodyPoseRef.current.rotation.set(0.08, 0, 0);
            bodyPoseRef.current.position.set(0, 0, 0);
          }
        },
        setVisible(visible: boolean) {
          const root = rootRef.current;
          if (root) root.visible = visible;
        },
      }),
      [resolvedSide, shoulderWorlds, runnerShoulders, scratch, placement],
    );

    const armWorldRadius = arm.radius * BATTER_MODEL_SCALE;
    const handWorldRadius = hand.radius * BATTER_MODEL_SCALE;
    const primitiveHeadgear = (
      <>
        <mesh position={helmet.position} castShadow={false}>
          <sphereGeometry
            args={[
              helmet.radius,
              helmet.widthSegments,
              helmet.heightSegments,
              0,
              Math.PI * 2,
              0,
              helmet.thetaLength,
            ]}
          />
          <meshStandardMaterial color={uniform.helmet} roughness={0.45} />
        </mesh>
        <mesh
          position={visor.position}
          rotation={visor.rotation}
          castShadow={false}
        >
          <boxGeometry args={[...visor.size]} />
          <meshStandardMaterial color={uniform.helmet} roughness={0.5} />
        </mesh>
      </>
    );
    return (
      <group ref={rootRef} name="player-rig">
        <group
          ref={placementRef}
          position={placement.position}
          rotation={[0, placement.rotationY, 0]}
        >
          <group ref={bodyPoseRef} scale={BATTER_MODEL_SCALE}>
            <mesh position={torso.position} castShadow={false}>
              <cylinderGeometry
                args={[
                  torso.radiusTop,
                  torso.radiusBottom,
                  torso.height,
                  torso.radialSegments,
                ]}
              />
              <meshStandardMaterial color={uniform.jersey} roughness={0.75} />
            </mesh>

            <mesh position={neck.position} castShadow={false}>
              <cylinderGeometry
                args={[
                  neck.radiusTop,
                  neck.radiusBottom,
                  neck.height,
                  neck.radialSegments,
                ]}
              />
              <meshStandardMaterial color={BATTER_COLORS.skin} roughness={0.65} />
            </mesh>

            <group
              ref={headPivotRef}
              rotation={[0, resolveBatterHeadLocalYaw(placement), 0]}
            >
              <mesh position={head.position} castShadow={false}>
                <sphereGeometry
                  args={[head.radius, head.widthSegments, head.heightSegments]}
                />
                <meshStandardMaterial color={BATTER_COLORS.skin} roughness={0.6} />
              </mesh>

              {uniform.id === 'YANKEES' ? (
                <YankeeCap
                  head={{ radius: head.radius, position: head.position }}
                  fallback={primitiveHeadgear}
                />
              ) : uniform.id === 'METS' ? (
                <MetsCap
                  head={{ radius: head.radius, position: head.position }}
                  fallback={primitiveHeadgear}
                />
              ) : (
                primitiveHeadgear
              )}
            </group>
          </group>
        </group>

        {[0, 1].map((index) => (
          <mesh
            key={`batter-arm-${index}`}
            ref={(el) => {
              armRefs.current[index] = el;
            }}
            position={initialArms[index].midpoint}
            quaternion={initialArms[index].quaternion}
            scale={[1, initialArms[index].length, 1]}
            castShadow={false}
          >
            <cylinderGeometry
              args={[armWorldRadius, armWorldRadius, 1, arm.radialSegments]}
            />
            <meshStandardMaterial color={uniform.sleeves} roughness={0.7} />
          </mesh>
        ))}

        {[0, 1].map((index) => {
          const handPosition = index === 0 ? initialHands.left : initialHands.right;
          return (
            <mesh
              key={`batter-hand-${index}`}
              ref={(el) => {
                handRefs.current[index] = el;
              }}
              position={[handPosition.x, handPosition.y, handPosition.z]}
              castShadow={false}
            >
              <sphereGeometry
                args={[handWorldRadius, hand.widthSegments, hand.heightSegments]}
              />
              <meshStandardMaterial color={BATTER_COLORS.skin} roughness={0.6} />
            </mesh>
          );
        })}
      </group>
    );
  }),
);

// Backward-compatible export for existing callers/tests.
export const BatterModel = PlayerRig;

export type { BatterSide } from './batterPlacement';
