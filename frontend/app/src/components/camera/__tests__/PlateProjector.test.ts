import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { computePlateProjection } from '../PlateProjector.tsx';

function makePitchCamera(): THREE.PerspectiveCamera {
  const camera = new THREE.PerspectiveCamera(45, 16 / 9, 1, 500);
  camera.position.set(0, 5.5, 12);
  camera.lookAt(0, 2.2, 0);
  camera.updateMatrixWorld();
  return camera;
}

describe('PlateProjector per-batter zone projection', () => {
  it('defaults to [1.50, 3.50] when szBot/szTop are omitted or invalid', () => {
    const camera = makePitchCamera();
    const size = { width: 1280, height: 720 };
    const defaultProj = computePlateProjection(camera, size);
    const explicitDefaultProj = computePlateProjection(camera, size, 1.5, 3.5);
    const invalidProj = computePlateProjection(camera, size, 4.0, 2.0);

    assert.deepEqual(defaultProj, explicitDefaultProj);
    assert.deepEqual(defaultProj, invalidProj);
  });

  it('shifts projected zoneTopRatio and zoneBottomRatio with per-batter szBot and szTop', () => {
    const camera = makePitchCamera();
    const size = { width: 1280, height: 720 };
    const standardProj = computePlateProjection(camera, size, 1.5, 3.5);
    const tallProj = computePlateProjection(camera, size, 1.75, 3.9);
    const shortProj = computePlateProjection(camera, size, 1.3, 3.1);

    // Smaller yRatio is higher on screen
    assert.ok(tallProj.zoneTopRatio < standardProj.zoneTopRatio);
    assert.ok(tallProj.zoneBottomRatio < standardProj.zoneBottomRatio);
    assert.ok(shortProj.zoneTopRatio > standardProj.zoneTopRatio);
    assert.ok(shortProj.zoneBottomRatio > standardProj.zoneBottomRatio);
    assert.ok(tallProj.zoneTopRatio < tallProj.zoneBottomRatio);
    assert.ok(shortProj.zoneTopRatio < shortProj.zoneBottomRatio);
  });
});
