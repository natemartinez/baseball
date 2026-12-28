import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from 'three';

import {
  BASE_1B_POS,
  BASE_2B_POS,
  BASE_3B_POS,
  FOUL_POLE_HEIGHT,
  HOME_PLATE_CIRCLE_POS,
  HOME_PLATE_CIRCLE_RADIUS,
  HOME_PLATE_DEPTH,
  HOME_PLATE_HALF_WIDTH,
  createOutfieldWallCapGeometry,
  createOutfieldWallGeometry,
  warningTrackShape,
} from '../fieldGeometry';
import {
  FOUL_POLE_GOLD,
  FieldScene,
  OUTFIELD_TURF_CENTER_Z,
  OUTFIELD_TURF_SIZE,
  WALL_COLOR,
  WALL_TRIM_COLOR,
  buildDebugZoneGeometries,
} from '../FieldScene';
import { FIELDING_ZONES, buildZonePolygonStatcast } from '../../../services/fielders';
import { FoulPoles, FOUL_POLE_COLOR } from '../FoulPoles';
import {
  WallDistanceMarkers,
  WALL_DISTANCE_MARKERS,
} from '../WallDistanceMarkers';

describe('FieldScene Outfield Wall & Warning Track Integration', () => {
  it('exports wall and warning track geometry instances without runtime errors', () => {
    const wallGeom = createOutfieldWallGeometry();
    const capGeom = createOutfieldWallCapGeometry();
    assert.ok(wallGeom instanceof THREE.BufferGeometry);
    assert.ok(capGeom instanceof THREE.BufferGeometry);
    assert.ok(warningTrackShape instanceof THREE.Shape);

    // Verify geometries contain valid vertex and index buffers
    assert.ok((wallGeom.getAttribute('position')?.count ?? 0) > 0);
    assert.ok((capGeom.getAttribute('position')?.count ?? 0) > 0);
    assert.ok((wallGeom.getIndex()?.count ?? 0) > 0);
    assert.ok((capGeom.getIndex()?.count ?? 0) > 0);
  });

  it('preserves plate projection and base positions unchanged', () => {
    assert.equal(HOME_PLATE_HALF_WIDTH, 17 / 12 / 2);
    assert.equal(HOME_PLATE_DEPTH, 17 / 12);
    assert.deepEqual(BASE_1B_POS, [63.64, 0.1, -63.64]);
    assert.deepEqual(BASE_2B_POS, [0, 0.1, -127.28]);
    assert.deepEqual(BASE_3B_POS, [-63.64, 0.1, -63.64]);
    assert.deepEqual(HOME_PLATE_CIRCLE_POS, [0, 0.02, 0]);
    assert.equal(HOME_PLATE_CIRCLE_RADIUS, 13.0);
  });

  it('exports FieldScene component and local outfield theme constants mirroring colors.field', () => {
    assert.equal(typeof FieldScene, 'function');
    assert.equal(WALL_COLOR, '#12212C');
    assert.equal(WALL_TRIM_COLOR, '#1F3546');
    assert.equal(FOUL_POLE_GOLD, '#FFD700');
  });

  it('maintains foul pole specifications for integrated perimeter', () => {
    assert.equal(FOUL_POLE_COLOR, '#FFD700');
    assert.equal(FOUL_POLE_HEIGHT, 32.0);
    const element = FoulPoles();
    assert.ok(element, 'FoulPoles element must be instantiated cleanly');
  });

  it('ensures clean geometry disposal for memory management', () => {
    const wall = createOutfieldWallGeometry();
    const cap = createOutfieldWallCapGeometry();
    assert.doesNotThrow(() => {
      wall.dispose();
      cap.dispose();
    });
  });

  it('integrates wall distance markers on fence perimeter', () => {
    assert.equal(WALL_DISTANCE_MARKERS.length, 5);
    const element = WallDistanceMarkers();
    assert.ok(element, 'WallDistanceMarkers element must be instantiated cleanly');
    assert.equal(element.type, 'group');
  });

  it('sizes background turf plane to cover expanded 420 ft outfield without void clipping', () => {
    assert.ok(OUTFIELD_TURF_SIZE >= 1000);
    assert.ok(OUTFIELD_TURF_CENTER_Z - OUTFIELD_TURF_SIZE / 2 <= -800);
    assert.ok(OUTFIELD_TURF_CENTER_Z + OUTFIELD_TURF_SIZE / 2 >= 100);
  });

  it('builds 3D ShapeGeometry and [x, 0.09, -y] lineLoop outlines for all 9 fielding zones and wires DebugZonesOverlay', () => {
    const entries = buildDebugZoneGeometries(FIELDING_ZONES, 420);
    assert.equal(entries.length, 9);

    const cfEntry = entries.find((e) => e.zone.id === 'CF')!;
    assert.ok(cfEntry.fillGeometry instanceof THREE.ShapeGeometry);
    assert.ok(cfEntry.outlineGeometry instanceof THREE.BufferGeometry);

    const expectedCf = buildZonePolygonStatcast(cfEntry.zone, 420);
    const outlinePos = cfEntry.outlineGeometry.getAttribute('position');
    assert.equal(outlinePos.count, expectedCf.length);
    for (let i = 0; i < expectedCf.length; i++) {
      assert.ok(Math.abs(outlinePos.getX(i) - expectedCf[i][0]) < 1e-4);
      assert.ok(Math.abs(outlinePos.getY(i) - 0.09) < 1e-4);
      assert.ok(Math.abs(outlinePos.getZ(i) - (-expectedCf[i][1])) < 1e-4);
    }

    // Verify rotating fillGeometry (x, y, 0) by [-Math.PI / 2, 0, 0] at [0, 0.08, 0] maps to [x, 0.08, -y]
    const fillPos = cfEntry.fillGeometry.getAttribute('position');
    const euler = new THREE.Euler(-Math.PI / 2, 0, 0);
    let maxRotatedZ = -Infinity;
    let minRotatedZ = Infinity;
    for (let i = 0; i < fillPos.count; i++) {
      const v = new THREE.Vector3(fillPos.getX(i), fillPos.getY(i), fillPos.getZ(i))
        .applyEuler(euler)
        .add(new THREE.Vector3(0, 0.08, 0));
      assert.ok(Math.abs(v.y - 0.08) < 1e-4);
      maxRotatedZ = Math.max(maxRotatedZ, v.z);
      minRotatedZ = Math.min(minRotatedZ, v.z);
    }
    const maxCfY = Math.max(...expectedCf.map(([, y]) => y));
    assert.ok(Math.abs(maxRotatedZ - (-145)) < 1e-3, `CF near z should be -145, got ${maxRotatedZ}`);
    assert.ok(
      Math.abs(minRotatedZ - (-maxCfY)) < 1e-3 && minRotatedZ <= -419.5,
      `CF far z should match -${maxCfY}, got ${minRotatedZ}`,
    );

    for (const entry of entries) {
      entry.fillGeometry.dispose();
      entry.outlineGeometry.dispose();
    }

    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../FieldScene.tsx'), 'utf8');
    const overlaySection = source.slice(source.indexOf('function DebugZonesOverlay'));
    assert.match(overlaySection, /buildDebugZoneGeometries/);
    assert.match(overlaySection, /useState<DebugZoneGeometryEntry\[]>\(\[]\)/);
    assert.equal(overlaySection.includes('useMemo('), false);
    assert.match(overlaySection, /<lineLoop/);
    assert.equal(overlaySection.includes('<planeGeometry'), false);
  });
});
