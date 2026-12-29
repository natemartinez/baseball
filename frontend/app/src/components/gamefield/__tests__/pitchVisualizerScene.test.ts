import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { DEFAULT_PITCH_TRAIL_LOOK, resolvePitchTrailLook } from '../pitchTrailProfile';
import {
  buildZeroBreakPath,
  resolveShadowScale,
} from '../pitchTrailGeometry';
import {
  resolveLiveShadowTransform,
  resolveLiveTrailLook,
} from '../PitchVisualizer';
import { buildPitchReferenceLineGeometry } from '../PitchReferenceLine';
import type { PitchPath } from '../pitchPath';

const KNUCKLE_CURVE_PATH: PitchPath = {
  release: [-1.9, 5.7, -54.5],
  plate: [-0.2, 1.7, 0],
  pfx: [-0.35, -1.0],
  flightTime: 0.44,
};

function readComponent(name: string): string {
  return readFileSync(new URL(`../${name}`, import.meta.url), 'utf8');
}

function frameBody(source: string): string {
  const start = source.indexOf('useFrame(');
  assert.ok(start >= 0, 'useFrame callback must exist');
  const end = source.indexOf('\n  });', start);
  assert.ok(end > start, 'useFrame callback must be readable');
  return source.slice(start, end);
}

describe('Live pitch trail look and shadow helpers', () => {
  it('uses the shared family look and falls back to the neutral other family', () => {
    const look = resolvePitchTrailLook({
      name: 'Knuckle Curve',
      velocityMph: 82,
      spinRpm: 2600,
      horizontalBreakIn: -7,
      verticalBreakIn: -12,
    });
    assert.deepEqual(resolveLiveTrailLook(look), look);
    assert.equal(resolveLiveTrailLook(look).color, '#E62626');
    assert.equal(resolveLiveTrailLook(null), DEFAULT_PITCH_TRAIL_LOOK);
    assert.equal(resolveLiveTrailLook(undefined), DEFAULT_PITCH_TRAIL_LOOK);
  });

  it('updates shadow position in X/Z and scales equally on the ground plane', () => {
    const point = { x: 0.4, y: 4.25, z: -12.5 };
    const transform = resolveLiveShadowTransform(point);
    assert.deepEqual(transform.position, [point.x, 0.02, point.z]);
    const expectedScale = resolveShadowScale(point.y);
    assert.equal(transform.scale[0], expectedScale);
    assert.equal(transform.scale[1], 1);
    assert.equal(transform.scale[2], expectedScale);
  });
});

describe('Static pitch reference line', () => {
  it('builds one static BufferGeometry from the corrected zero-break path', () => {
    const ghost = buildZeroBreakPath(KNUCKLE_CURVE_PATH);
    const geometry = buildPitchReferenceLineGeometry(ghost, { sampleCount: 32 });
    const positions = geometry.getAttribute('position');
    assert.equal(geometry.type, 'BufferGeometry');
    assert.equal(positions.count, 31 * 2);
    assert.ok(Math.abs(positions.getX(0) - ghost.release[0]) < 1e-4);
    assert.ok(Math.abs(positions.getY(0) - ghost.release[1]) < 1e-4);
    assert.ok(Math.abs(positions.getZ(0) - ghost.release[2]) < 1e-4);
    const last = positions.count - 1;
    assert.ok(Math.abs(positions.getX(last) - ghost.plate[0]) < 1e-4);
    assert.ok(Math.abs(positions.getY(last) - ghost.plate[1]) < 1e-4);
    assert.ok(Math.abs(positions.getZ(last) - ghost.plate[2]) < 1e-4);
    geometry.dispose();
  });
});

describe('PitchVisualizer layer wiring and native safety', () => {
  it('uses the ActivePitch trail look, corrected zero-break ghost, and frame-updated shadow', () => {
    const source = readComponent('PitchVisualizer.tsx');
    assert.match(source, /resolveLiveTrailLook/);
    assert.match(source, /const trailLook = resolveLiveTrailLook\(trail\)/);
    assert.match(source, /width=\{trailLook\.width\}/);
    assert.match(source, /color=\{trailLook\.color\}/);
    assert.doesNotMatch(source, /#ff0044/);
    assert.match(source, /buildZeroBreakPath/);
    assert.match(source, /breakPowerForFamily\(trailLook\.family\)/);
    assert.match(source, /<PitchReferenceLine/);
    assert.match(source, /resolveShadowScale\(point\.y\)/);
    assert.match(source, /shadow\.position\.set/);
    assert.match(source, /shadow\.scale\.set/);
    assert.match(source, /rotateX\(-Math\.PI \/ 2\)/);
    assert.match(source, /shadowGeometry\.dispose\(\)/);
    const scene = readComponent('FieldScene.tsx');
    assert.match(scene, /trail=\{activePitch\.trail\}/);
    assert.match(scene, /animation=\{activePitch\.animation\}/);
  });

  it('does not allocate or update React state inside the live frame callback', () => {
    const source = readComponent('PitchVisualizer.tsx');
    const frame = frameBody(source);
    assert.doesNotMatch(frame, /new\s+THREE\./);
    assert.doesNotMatch(frame, /new\s+(Float32Array|Uint16Array|Uint32Array)/);
    assert.doesNotMatch(frame, /\bset(?!FromAxisAngle\()[A-Z][A-Za-z]*\(/);
    assert.doesNotMatch(frame, /useMemo|useState/);
  });

  it('keeps the reusable reference line static and disposes its geometry', () => {
    const source = readComponent('PitchReferenceLine.tsx');
    assert.doesNotMatch(source, /useFrame\(/);
    assert.match(source, /buildPitchReferenceLineGeometry/);
    assert.match(source, /useMemo/);
    assert.match(source, /geometry\.dispose\(\)/);
  });
});
