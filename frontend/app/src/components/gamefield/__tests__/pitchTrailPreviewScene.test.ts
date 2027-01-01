import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as THREE from 'three';

import type { PitchArsenalItem } from '../../../types/api';
import {
  MIRAGE_FRACTIONS,
  buildPitchTrailScene,
} from '../PitchTrailPreview';
import { buildPitchTrailProfile } from '../pitchTrailProfile';

const knuckleCurve: PitchArsenalItem = {
  name: 'Knuckle Curve',
  category: 'BREAKING',
  velocity_mph: 82,
  spin_rpm: 2600,
  break_rating: 90,
  control_rating: 75,
  horizontal_break_in: -7,
  induced_vertical_break_in: -12,
  statcast: {
    whiff_pct: 30,
    chase_pct: 28,
    gb_pct: 45,
    stuff_plus: 110,
    zone_pct: 48,
    run_value: -3,
  },
};

const previewInput = {
  pitch: knuckleCurve,
  pitcherHand: 'R' as const,
  release: [-1.9, 5.7, -54.5] as [number, number, number],
  target: { x: -0.2, z: 1.7 },
  effectiveness: 85,
};

function readComponent(name: string): string {
  return readFileSync(
    new URL(`../${name}`, import.meta.url),
    'utf8',
  );
}

function assertNoClutter(objects: THREE.Object3D[]) {
  assert.equal(
    objects.filter((object) => (object as THREE.Points).isPoints).length,
    0,
    'marker Points must not be present',
  );
  assert.equal(
    objects.filter((object) => (object as THREE.Line).isLine).length,
    0,
    'Line/LineSegments guides must not be present',
  );
  assert.ok(!objects.some((object) => object.name === 'trail-tapered'));
  assert.ok(!objects.some((object) => object.name === 'zero-break-ghost'));
  assert.ok(!objects.some((object) => object.name === 'drop-ticks'));
  assert.ok(!objects.some((object) => object.name === 'apex-ring'));
  assert.ok(!objects.some((object) => object.name === 'end-marker'));
  assert.ok(!objects.some((object) => object.name === 'release-marker'));
}

describe('PitchTrailPreview scene composition', () => {
  it('renders exactly seven mirage spheres in one InstancedMesh with no clutter', () => {
    const scene = buildPitchTrailScene(previewInput);
    const objects = scene.objects;

    assert.equal(objects.length, 1, 'preview scene should contain only the mirage instanced mesh');
    assertNoClutter(objects);

    const mirages = objects[0] as THREE.InstancedMesh;
    assert.ok(mirages.isInstancedMesh, 'mirage object must be an InstancedMesh');
    assert.equal(mirages.name, 'mirage-trail');
    assert.equal(mirages.count, 7);
    assert.equal(mirages.count, MIRAGE_FRACTIONS.length);
    assert.equal(mirages.frustumCulled, false);
    assert.ok(mirages.geometry instanceof THREE.SphereGeometry);

    const material = mirages.material as THREE.MeshBasicMaterial;
    assert.equal(material.color.getHexString(), 'ffffff');
    assert.equal(material.transparent, true);
    assert.equal(material.opacity, 0.48);
    assert.equal(material.depthWrite, false);

    const profile = buildPitchTrailProfile(previewInput);
    const lastSample = profile.samples[profile.samples.length - 1];
    assert.deepEqual(scene.finalPoint, lastSample);
    assert.equal(scene.finalPoint.z, 0);

    const matrix = new THREE.Matrix4();
    const position = new THREE.Vector3();
    const quaternion = new THREE.Quaternion();
    const scale = new THREE.Vector3();

    mirages.getMatrixAt(0, matrix);
    matrix.decompose(position, quaternion, scale);
    const firstZ = position.z;
    assert.ok(Math.abs(scale.x - 0.68) < 1e-6, 'first mirage scale should start at 0.68');
    assert.ok(firstZ < 0, 'first mirage should be before the plate');

    mirages.getMatrixAt(6, matrix);
    matrix.decompose(position, quaternion, scale);
    const lastZ = position.z;
    assert.ok(Math.abs(scale.x - 0.95) < 1e-6, 'last mirage scale should end at 0.95');
    assert.ok(lastZ > firstZ, 'mirages should progress toward the plate');
    assert.ok(lastZ < scene.finalPoint.z, 'mirage ghosts should stop before the final plate ball');

    const firstColor = new THREE.Color();
    const lastColor = new THREE.Color();
    mirages.getColorAt(0, firstColor);
    mirages.getColorAt(6, lastColor);
    const expectedLast = new THREE.Color('#e62626');
    assert.ok(
      Math.abs(lastColor.r - expectedLast.r) < 1e-4 &&
        Math.abs(lastColor.g - expectedLast.g) < 1e-4 &&
        Math.abs(lastColor.b - expectedLast.b) < 1e-4,
      'last mirage should reach the Knuckle Curve mirage color',
    );
    assert.notEqual(firstColor.getHexString(), lastColor.getHexString());

    assert.ok(scene.disposables.length >= 3);
    for (const disposable of scene.disposables) {
      assert.equal(typeof disposable.dispose, 'function');
    }
    assert.ok(scene.disposables.includes(mirages.geometry));
    assert.ok(scene.disposables.includes(material));
    assert.ok(scene.disposables.includes(mirages));
  });

  it('uses each pitch family mirage color and keeps the scene clean', () => {
    const fastball: PitchArsenalItem = {
      ...knuckleCurve,
      name: '4-Seam Fastball',
      category: 'FASTBALL',
      velocity_mph: 96,
      horizontal_break_in: -6,
      induced_vertical_break_in: 16,
    };
    const scene = buildPitchTrailScene({
      ...previewInput,
      pitch: fastball,
    });
    assertNoClutter(scene.objects);
    const mirages = scene.objects.find(
      (object) => (object as THREE.InstancedMesh).isInstancedMesh,
    ) as THREE.InstancedMesh;
    assert.ok(mirages);
    assert.equal(mirages.count, 7);
    const lastColor = new THREE.Color();
    mirages.getColorAt(mirages.count - 1, lastColor);
    const expected = new THREE.Color('#38BDF8');
    assert.ok(
      Math.abs(lastColor.r - expected.r) < 1e-4 &&
        Math.abs(lastColor.g - expected.g) < 1e-4 &&
        Math.abs(lastColor.b - expected.b) < 1e-4,
    );
  });
});

describe('PitchTrailPreview native-safety and input stability', () => {
  it('renders only mirage trail objects without a duplicate BaseballMesh, disposes resources, and avoids useFrame', () => {
    const source = readComponent('PitchTrailPreview.tsx');
    assert.match(source, /disposables\.forEach\([\s\S]*?dispose/);
    assert.match(source, /preview\?\.pitch\?\.name/);
    assert.doesNotMatch(source, /<BaseballMesh/);
    assert.doesNotMatch(source, /import\s+\{\s*BaseballMesh\s*\}/);
    assert.doesNotMatch(source, /sphereGeometry/);
    assert.doesNotMatch(source, /useFrame\(/);
    assert.doesNotMatch(source, /pulseMaterials/);
    assert.doesNotMatch(source, /trail-tapered/);
    assert.doesNotMatch(source, /samplePitchTrailMarkers/);
  });
});
