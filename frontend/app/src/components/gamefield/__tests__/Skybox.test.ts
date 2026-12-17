import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

import {
  SKYBOX_FACE_COUNT,
  SKYBOX_FACE_ORDER,
  SKYBOX_FACE_URLS,
} from '../skyboxModel';

describe('Skybox', () => {
  it('maps the six cube faces in CubeTextureLoader order', () => {
    assert.deepEqual([...SKYBOX_FACE_ORDER], ['rt', 'lf', 'up', 'dn', 'ft', 'bk']);
    assert.equal(SKYBOX_FACE_ORDER.length, SKYBOX_FACE_COUNT);
    assert.equal(SKYBOX_FACE_URLS.length, SKYBOX_FACE_COUNT);
  });

  it('hosts all six default skybox faces under public/skybox', () => {
    for (const face of SKYBOX_FACE_ORDER) {
      const assetPath = new URL(`../../../../public/skybox/${face}.png`, import.meta.url);
      assert.ok(existsSync(assetPath), `missing skybox face ${face}.png`);
    }
  });

  it('mounts Skybox in FieldScene and keeps native on a no-op fallback', () => {
    const sceneSource = readFileSync(new URL('../FieldScene.tsx', import.meta.url), 'utf8');
    const nativeSource = readFileSync(new URL('../Skybox.native.tsx', import.meta.url), 'utf8');

    assert.match(sceneSource, /import \{ Skybox \} from '\.\/Skybox'/);
    assert.match(sceneSource, /<Skybox \/>/);
    assert.doesNotMatch(nativeSource, /CubeTextureLoader|TextureLoader/);
  });
});
