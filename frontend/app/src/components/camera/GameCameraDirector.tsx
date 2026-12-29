import React, { useEffect, useLayoutEffect, useRef } from 'react';
import * as THREE from 'three';

import {
  BASE_ASPECT,
  CAMERA_FAR_CLIP,
  computeFollowBallPose,
  getResponsiveCameraShot,
  samplePlayCameraState,
  type CameraShot,
} from './cameraShots';
import type { GameCameraMode } from './types';
import type { ActiveBattedBallData } from '../gamefield/types';
import { useFrame, useThree } from '../gamefield/useThree';
import { useGameStore } from '../../store/gameStore';

export interface GameCameraDirectorProps {
  mode: GameCameraMode;
  activeBattedBall?: ActiveBattedBallData | null;
}

/**
 * Snaps camera position, rotation, and FOV for static modes (PITCH, BIRDSEYE)
 * or initial tracking placement.
 */
function applyStaticShot(
  camera: THREE.Camera,
  shot: CameraShot,
  aspect: number,
) {
  camera.position.set(shot.position[0], shot.position[1], shot.position[2]);
  const target = new THREE.Vector3(shot.target[0], shot.target[1], shot.target[2]);
  camera.quaternion.setFromRotationMatrix(
    new THREE.Matrix4().lookAt(camera.position, target, camera.up),
  );

  const perspective = camera as THREE.PerspectiveCamera;
  if (typeof perspective.fov === 'number') {
    perspective.fov = shot.fov;
    perspective.aspect = aspect;
    perspective.near = 1.0;
    perspective.far = CAMERA_FAR_CLIP;
    perspective.updateProjectionMatrix();
  }

  camera.updateMatrixWorld();
}

/**
 * Camera owner for the Pitch -> Contact -> Result sequence.
 *
 * Runs when the mode or viewport aspect ratio changes for static shots (PITCH, BIRDSEYE),
 * and dynamically executes smooth translating isometric tracking of batted balls in useFrame
 * without triggering React re-renders or garbage collection overhead.
 */
export const GameCameraDirector = React.memo(function GameCameraDirector({
  mode,
  activeBattedBall,
}: GameCameraDirectorProps) {
  const camera = useThree((state) => state.camera);
  const size = useThree((state) => state.size);

  // Persistent hot-path vectors allocated once on mount (0 GC churn)
  const currentTarget = useRef(new THREE.Vector3(0, 1.0, -30));
  const tempTarget = useRef(new THREE.Vector3());
  const tempPosition = useRef(new THREE.Vector3());
  const elapsedRef = useRef(0);
  const lastBattedBallRef = useRef<ActiveBattedBallData | null>(null);

  useLayoutEffect(() => {
    if (size.width <= 0 || size.height <= 0) return;

    const aspect = size.width / size.height;

    const isDynamic = mode === 'TRACKING' || mode === 'GROUNDER';
    if (!isDynamic) {
      elapsedRef.current = 0;
      lastBattedBallRef.current = null;
      const shot = getResponsiveCameraShot(mode, aspect);
      applyStaticShot(camera, shot, aspect);
      currentTarget.current.set(shot.target[0], shot.target[1], shot.target[2]);
      return;
    }

    // Preserve current camera position so dynamic tracking glides smoothly out of PITCH
    // instead of cutting abruptly. Update projection aspect if the viewport resized.
    const perspective = camera as THREE.PerspectiveCamera;
    if (typeof perspective.aspect === 'number' && Math.abs(perspective.aspect - aspect) > 1e-4) {
      perspective.aspect = aspect;
      perspective.near = 1.0;
      perspective.far = CAMERA_FAR_CLIP;
      perspective.updateProjectionMatrix();
    }
  }, [camera, mode, activeBattedBall, size.width, size.height]);

  useEffect(() => {
    return () => {
      elapsedRef.current = 0;
      lastBattedBallRef.current = null;
    };
  }, []);

  useFrame((_state, delta) => {
    // Guardrail: Only track during dynamic modes (TRACKING / GROUNDER) when active batted ball data exists
    const isDynamic = mode === 'TRACKING' || mode === 'GROUNDER';
    if (!isDynamic || !activeBattedBall) {
      if (lastBattedBallRef.current !== null) {
        lastBattedBallRef.current = null;
        elapsedRef.current = 0;
      }
      return;
    }

    // Reset trajectory timer if a new batted ball instance is supplied
    if (lastBattedBallRef.current !== activeBattedBall) {
      lastBattedBallRef.current = activeBattedBall;
      elapsedRef.current = 0;
    }

    if (useGameStore.getState().isBattedBallPaused) {
      return;
    }

    // Defensive clamping on delta to prevent camera jumps on backgrounding/lag
    const dt = Math.min(delta, 0.1);
    elapsedRef.current += dt;

    // Sample live ball state across batted-ball flight and base throws
    const { groundPos, travelDirection, ballHeight, isThrowPhase, throwTargetScenePos } =
      samplePlayCameraState(
        activeBattedBall.samples,
        elapsedRef.current,
        activeBattedBall.hangTime,
        activeBattedBall.events,
        activeBattedBall.throws,
      );

    const progress = Math.min(1.0, elapsedRef.current / Math.max(0.05, activeBattedBall.hangTime));
    const aspect =
      size.width > 0 && size.height > 0 ? size.width / size.height : BASE_ASPECT;

    const targetShot = computeFollowBallPose({
      ballGroundPos: groundPos,
      travelDirection,
      ballHeight,
      progress,
      isGrounder: mode === 'GROUNDER',
      isThrowPhase,
      throwTargetPos: throwTargetScenePos,
      landingPos: activeBattedBall.landingPos,
      aspect,
      launchAngle: activeBattedBall.launchAngle,
    });

    tempPosition.current.set(
      targetShot.position[0],
      targetShot.position[1],
      targetShot.position[2],
    );
    tempTarget.current.set(
      targetShot.target[0],
      targetShot.target[1],
      targetShot.target[2],
    );

    // Frame-rate independent exponential smoothing: smooth liftoff out of PITCH + responsive follow
    const posRate = elapsedRef.current < 0.45 ? 4.8 : 6.2;
    const posAlpha = 1 - Math.exp(-posRate * dt);
    const targetAlpha = 1 - Math.exp(-11.0 * dt);
    const fovAlpha = 1 - Math.exp(-5.5 * dt);

    camera.position.lerp(tempPosition.current, posAlpha);
    currentTarget.current.lerp(tempTarget.current, targetAlpha);
    camera.lookAt(currentTarget.current);

    if ('fov' in camera && typeof camera.fov === 'number' && Math.abs(camera.fov - targetShot.fov) > 0.05) {
      camera.fov = THREE.MathUtils.lerp(camera.fov, targetShot.fov, fovAlpha);
      camera.updateProjectionMatrix();
    }
  });

  return null;
});
