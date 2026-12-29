import React, { useEffect, useMemo } from 'react';
import * as THREE from 'three';

import { BaseballMesh } from './BaseballMesh';
import type { PitchPathPoint } from './pitchPath';
import {
  buildPitchTrailProfile,
  type PitchTrailPreviewInput,
} from './pitchTrailProfile';

export const MIRAGE_FRACTIONS = [
  0.14, 0.30, 0.45, 0.59, 0.72, 0.83, 0.92,
] as const;

export const MIRAGE_BASE_RADIUS = 0.12;
const MIRAGE_MATERIAL_OPACITY = 0.48;
const MIRAGE_SLATE_COLOR = '#1e293b';
const MIRAGE_SCALE_START = 0.68;
const MIRAGE_SCALE_END = 0.95;
const MIRAGE_TINT_START = 0.35;
const MIRAGE_TINT_END = 1.0;

export interface PitchTrailScene {
  objects: THREE.Object3D[];
  finalPoint: PitchPathPoint;
  disposables: Array<{ dispose: () => void }>;
}

function samplePointAtFraction(
  samples: PitchPathPoint[],
  fraction: number,
): PitchPathPoint {
  if (samples.length === 0) return { x: 0, y: 0, z: 0 };
  if (samples.length === 1) return samples[0];
  const clamped = Math.max(0, Math.min(1, fraction));
  const scaled = clamped * (samples.length - 1);
  const lowIndex = Math.floor(scaled);
  const highIndex = Math.min(samples.length - 1, lowIndex + 1);
  const span = scaled - lowIndex;
  if (lowIndex === highIndex || span <= 1e-9) {
    return samples[lowIndex];
  }
  const low = samples[lowIndex];
  const high = samples[highIndex];
  return {
    x: low.x + (high.x - low.x) * span,
    y: low.y + (high.y - low.y) * span,
    z: low.z + (high.z - low.z) * span,
  };
}

export interface BuildPitchMiragesOptions {
  samples: PitchPathPoint[];
  colorHex: string;
  baseRadius?: number;
}

export interface PitchMirageResult {
  object: THREE.InstancedMesh;
  geometry: THREE.SphereGeometry;
  material: THREE.MeshBasicMaterial;
}

export function buildPitchMirages({
  samples,
  colorHex,
  baseRadius = MIRAGE_BASE_RADIUS,
}: BuildPitchMiragesOptions): PitchMirageResult | null {
  if (samples.length < 2) return null;

  const geometry = new THREE.SphereGeometry(baseRadius, 12, 12);
  const material = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: MIRAGE_MATERIAL_OPACITY,
    depthWrite: false,
  });
  const mirages = new THREE.InstancedMesh(
    geometry,
    material,
    MIRAGE_FRACTIONS.length,
  );
  mirages.name = 'mirage-trail';
  mirages.frustumCulled = false;
  mirages.instanceMatrix.setUsage(THREE.StaticDrawUsage);

  const slate = new THREE.Color(MIRAGE_SLATE_COLOR);
  const pitchColor = new THREE.Color(colorHex);
  const tint = new THREE.Color();
  const position = new THREE.Vector3();
  const quaternion = new THREE.Quaternion();
  const scale = new THREE.Vector3();
  const matrix = new THREE.Matrix4();
  const lastIndex = Math.max(1, MIRAGE_FRACTIONS.length - 1);

  for (let index = 0; index < MIRAGE_FRACTIONS.length; index += 1) {
    const point = samplePointAtFraction(samples, MIRAGE_FRACTIONS[index]);
    const u = index / lastIndex;
    const scaleValue =
      MIRAGE_SCALE_START + (MIRAGE_SCALE_END - MIRAGE_SCALE_START) * u;
    position.set(point.x, point.y, point.z);
    scale.setScalar(scaleValue);
    matrix.compose(position, quaternion, scale);
    mirages.setMatrixAt(index, matrix);
    tint.copy(slate).lerp(pitchColor, MIRAGE_TINT_START + (MIRAGE_TINT_END - MIRAGE_TINT_START) * u);
    mirages.setColorAt(index, tint);
  }

  mirages.instanceMatrix.needsUpdate = true;
  if (mirages.instanceColor) {
    mirages.instanceColor.needsUpdate = true;
  }

  return {
    object: mirages,
    geometry,
    material,
  };
}

export function buildPitchTrailScene(
  input: PitchTrailPreviewInput,
): PitchTrailScene {
  const profile = buildPitchTrailProfile(input);
  const { style, samples } = profile;
  const objects: THREE.Object3D[] = [];
  const disposables: Array<{ dispose: () => void }> = [];
  const finalPoint =
    samples.length > 0
      ? samples[samples.length - 1]
      : { x: 0, y: 0, z: 0 };

  const mirageResult = buildPitchMirages({
    samples,
    colorHex: style.mirageColor,
    baseRadius: MIRAGE_BASE_RADIUS,
  });
  if (mirageResult) {
    objects.push(mirageResult.object);
    disposables.push(
      mirageResult.geometry,
      mirageResult.material,
      mirageResult.object,
    );
  }

  return {
    objects,
    finalPoint,
    disposables,
  };
}

export function PitchTrailPreview({
  preview,
}: {
  preview: PitchTrailPreviewInput | null;
}) {
  const trailScene = useMemo<PitchTrailScene | null>(() => {
    if (!preview) return null;
    return buildPitchTrailScene(preview);
  }, [
    preview?.pitch?.id,
    preview?.pitch?.name,
    preview?.pitch?.category,
    preview?.pitch?.velocity_mph,
    preview?.pitch?.spin_rpm,
    preview?.pitch?.break_rating,
    preview?.pitch?.control_rating,
    preview?.pitch?.horizontal_break_in,
    preview?.pitch?.induced_vertical_break_in,
    preview?.pitch?.spin_axis_deg,
    preview?.pitcherHand,
    preview?.release[0],
    preview?.release[1],
    preview?.release[2],
    preview?.target.x,
    preview?.target.z,
    preview?.effectiveness,
  ]);

  useEffect(
    () => () => {
      if (!trailScene) return;
      trailScene.disposables.forEach((resource) => resource.dispose());
    },
    [trailScene],
  );

  if (!trailScene) return null;

  return (
    <>
      {trailScene.objects.map((object) => (
        <primitive key={object.uuid} object={object} />
      ))}
      <group
        position={[
          trailScene.finalPoint.x,
          trailScene.finalPoint.y,
          trailScene.finalPoint.z,
        ]}
      >
        <BaseballMesh
          radius={0.12}
          fallback={
            <mesh>
              <sphereGeometry args={[0.12, 16, 16]} />
              <meshBasicMaterial color="#ffffff" />
            </mesh>
          }
        />
      </group>
    </>
  );
}
