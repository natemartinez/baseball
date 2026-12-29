import { useEffect, useMemo } from 'react';
import * as THREE from 'three';

import type { PitchPath } from './pitchPath';
import {
  buildReferenceLineData,
  type ReferenceLineOptions,
} from './pitchTrailGeometry';

export interface PitchReferenceLineProps {
  path: PitchPath;
  color?: string;
  opacity?: number;
  sampleCount?: number;
  dashed?: boolean;
  dashOnFt?: number;
  dashOffFt?: number;
}

export function buildPitchReferenceLineGeometry(
  path: PitchPath,
  options: ReferenceLineOptions = {},
): THREE.BufferGeometry {
  const data = buildReferenceLineData(path, options);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
  geometry.computeBoundingSphere();
  return geometry;
}

export function PitchReferenceLine({
  path,
  color = '#94A3B8',
  opacity = 0.28,
  sampleCount = 32,
  dashed = true,
  dashOnFt = 1.4,
  dashOffFt = 0.7,
}: PitchReferenceLineProps) {
  const geometry = useMemo(
    () =>
      buildPitchReferenceLineGeometry(path, {
        sampleCount,
        dashed,
        dashOnFt,
        dashOffFt,
      }),
    [path, sampleCount, dashed, dashOnFt, dashOffFt],
  );

  useEffect(
    () => () => {
      geometry.dispose();
    },
    [geometry],
  );

  return (
    <lineSegments geometry={geometry} frustumCulled={false}>
      <lineBasicMaterial
        color={color}
        transparent
        opacity={opacity}
        depthWrite={false}
      />
    </lineSegments>
  );
}
