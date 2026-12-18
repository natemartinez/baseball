import React, { forwardRef, useImperativeHandle, useMemo, useRef } from 'react';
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
import { DEFAULT_TEAM_UNIFORM, type TeamUniform } from './teamUniforms';
import { YankeeCap } from './YankeeCap';

export interface BatterModelProps {
  batterSide?: BatterSide | null;
  uniform?: TeamUniform;
}

export interface BatterModelHandle {
  applyPose(pose: BatterPoseOutput): void;
}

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
 * Primitive batter rig. The body translates/rotates with the pose while the
 * arms and stacked hands follow world-space hand targets from BatterPose.
 */
export const BatterModel = React.memo(
  forwardRef<BatterModelHandle, BatterModelProps>(function BatterModel(
    { batterSide, uniform = DEFAULT_TEAM_UNIFORM },
    ref,
  ) {
    const resolvedSide: BatterSide = batterSide === 'L' ? 'L' : 'R';
    const placement = resolveBatterPlacement(resolvedSide);
    const { torso, head, neck, helmet, visor, arm, hand, shoulders } =
      BATTER_MESH_DIMENSIONS;
    const bodyPoseRef = useRef<THREE.Group>(null);
    const headPivotRef = useRef<THREE.Group>(null);
    const armRefs = useRef<Array<THREE.Mesh | null>>([null, null]);
    const handRefs = useRef<Array<THREE.Mesh | null>>([null, null]);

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

    useImperativeHandle(
      ref,
      () => ({
        applyPose(pose: BatterPoseOutput) {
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
          const targetsArray = [targets.left, targets.right];

          for (let index = 0; index < 2; index += 1) {
            const shoulder = shoulderWorlds[index];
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
        },
      }),
      [resolvedSide, shoulderWorlds, scratch, placement],
    );

    const armWorldRadius = arm.radius * BATTER_MODEL_SCALE;
    const handWorldRadius = hand.radius * BATTER_MODEL_SCALE;

    return (
      <group name="batter">
        <group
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
                  fallback={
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
                  }
                />
              ) : (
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

export type { BatterSide } from './batterPlacement';
