import React from 'react';
import { StyleSheet, View } from 'react-native';
import { Canvas } from '@react-three/fiber';

import { FieldScene } from './FieldScene';
import { FieldScrims } from './FieldScrims';
import { CAMERA_FAR_CLIP, PITCH_SHOT } from '../camera';
import type { GameFieldProps } from './types';
import { Colors } from '../../theme/colors';

export type { GameFieldProps } from './types';

/**
 * Procedural 3D ballpark rendered with React Three Fiber.
 *
 * The SVG figures, crowd, and stands were intentionally removed. The scene is
 * pure Three.js primitives with no textures; the dark scrims remain as a
 * screen-space overlay so the HUD stays legible.
 */
export const GameField = React.memo(function GameField({
  onPlateProjected,
  szBot,
  szTop,
  activePitch,
  onPitchComplete,
  activeBattedBall,
  onBattedBallComplete,
  cameraMode,
  controlMode,
  pitchPhase,
  battingInputEnabled,
  battingChargeRef,
  batSpec,
  batterSide,
  cpuSwingPlan,
  onBattingSwingSubmit,
  pitchPreview,
  tunnelComparisonEnabled,
  battingUniform,
  fieldingUniform,
}: GameFieldProps) {
  const mode = cameraMode ?? 'PITCH';
  const isBatting = controlMode === 'BATTING';
  return (
    <View accessible={false} style={styles.root}>
      <Canvas
        style={styles.canvas}
        camera={{
          position: PITCH_SHOT.position,
          fov: PITCH_SHOT.fov,
          near: 1.0,
          far: CAMERA_FAR_CLIP,
        }}
        gl={{ antialias: true, powerPreference: 'high-performance' }}
      >
        <FieldScene
          onPlateProjected={onPlateProjected}
          szBot={szBot}
          szTop={szTop}
          activePitch={activePitch}
          onPitchComplete={onPitchComplete}
          activeBattedBall={activeBattedBall}
          onBattedBallComplete={onBattedBallComplete}
          cameraMode={mode}
          controlMode={controlMode}
          pitchPhase={pitchPhase}
          battingInputEnabled={battingInputEnabled}
          battingChargeRef={battingChargeRef}
          batSpec={batSpec}
          batterSide={batterSide}
          cpuSwingPlan={cpuSwingPlan}
          onBattingSwingSubmit={onBattingSwingSubmit}
          pitchPreview={pitchPreview}
          tunnelComparisonEnabled={tunnelComparisonEnabled}
          battingUniform={battingUniform}
          fieldingUniform={fieldingUniform}
        />
      </Canvas>
      <FieldScrims birdseye={mode === 'BIRDSEYE' || mode === 'TRACKING' || mode === 'GROUNDER'} batting={isBatting} />
    </View>
  );
});

const styles = StyleSheet.create({
  root: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    overflow: 'hidden',
    backgroundColor: Colors.bgDeep,
    pointerEvents: 'none',
  },
  canvas: {
    flex: 1,
  },
});
