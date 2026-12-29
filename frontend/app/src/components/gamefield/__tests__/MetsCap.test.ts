import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';

import {
  DEFAULT_PLAYER_HEAD,
  METS_CAP_FIT,
  METS_CAP_HEAD_WIDTH_RATIO,
  METS_CAP_HEIGHT_SCALE,
  METS_CAP_MODEL_BOUNDS,
  METS_CAP_OVERALL_SCALE,
  METS_CAP_RIM_ANCHOR_RATIO,
  resolveMetsCapFit,
} from '../metsCapModel';

describe('Mets cap GLB integration', () => {
  it('derives scale and placement from head measurements', () => {
    const fit = resolveMetsCapFit(DEFAULT_PLAYER_HEAD);
    const modelWidth =
      METS_CAP_MODEL_BOUNDS.max[0] - METS_CAP_MODEL_BOUNDS.min[0];
    const expectedScale =
      (DEFAULT_PLAYER_HEAD.radius * 2 * METS_CAP_HEAD_WIDTH_RATIO) /
      modelWidth *
      METS_CAP_OVERALL_SCALE;
    assert.ok(Math.abs(fit.scale - expectedScale) < 1e-9);
    assert.ok(
      fit.scale * modelWidth < DEFAULT_PLAYER_HEAD.radius * 2,
      'cap should be visibly smaller than the head sphere diameter',
    );
    assert.ok(
      Math.abs(fit.scaleY - expectedScale * METS_CAP_HEIGHT_SCALE) < 1e-9,
    );
    assert.ok(METS_CAP_HEIGHT_SCALE >= 0.75 && METS_CAP_HEIGHT_SCALE <= 0.9);
    assert.ok(Math.abs(METS_CAP_FIT.scale - fit.scale) < 1e-9);
    assert.equal(fit.position[0], DEFAULT_PLAYER_HEAD.position[0]);
    assert.ok(Math.abs(
      fit.position[1] +
        METS_CAP_MODEL_BOUNDS.min[1] * fit.scaleY -
        (DEFAULT_PLAYER_HEAD.position[1] +
          DEFAULT_PLAYER_HEAD.radius * METS_CAP_RIM_ANCHOR_RATIO),
    ) < 1e-9);
  });

  it('scales proportionally when the avatar head size changes', () => {
    const base = resolveMetsCapFit(DEFAULT_PLAYER_HEAD);
    const larger = resolveMetsCapFit({ ...DEFAULT_PLAYER_HEAD, radius: 0.84 });
    const shifted = resolveMetsCapFit({
      radius: DEFAULT_PLAYER_HEAD.radius,
      position: [0.3, 6.0, -0.2],
    });
    assert.ok(Math.abs(larger.scale / base.scale - 2) < 1e-9);
    assert.ok(Math.abs(shifted.scale - base.scale) < 1e-9);
    assert.equal(shifted.position[0], 0.3);
    assert.ok(
      Math.abs(
        shifted.position[1] -
          base.position[1] -
          (6.0 - DEFAULT_PLAYER_HEAD.position[1]),
      ) < 1e-9,
    );
    assert.ok(Math.abs(shifted.position[2] - base.position[2] + 0.2) < 1e-9);
  });

  it('loads optimized mets-cap-runtime.glb once with GLTFLoader and platform asset resolvers', () => {
    const source = readFileSync(new URL('../MetsCap.tsx', import.meta.url), 'utf8');
    const webAssetSource = readFileSync(new URL('../metsCapAsset.web.ts', import.meta.url), 'utf8');
    const nativeAssetSource = readFileSync(new URL('../metsCapAsset.native.ts', import.meta.url), 'utf8');
    assert.match(webAssetSource, /mets-cap-runtime\.glb/);
    assert.match(nativeAssetSource, /require\('\.\.\/\.\.\/\.\.\/assets\/mets-cap-runtime\.glb'\)/);
    assert.match(nativeAssetSource, /Asset\.fromModule/);
    assert.match(source, /GLTFLoader/);
    assert.match(source, /capScenePromise/);
    assert.match(source, /resolveMetsCapFit\(head\)/);
    const runtimePath = new URL('../../../../assets/mets-cap-runtime.glb', import.meta.url);
    const runtimeSize = statSync(runtimePath).size;
    assert.ok(runtimeSize < 2_000_000, `expected optimized Mets cap < 2 MB, got ${runtimeSize}`);
  });

  it('swaps the Mets cap on both batter and fielder models', () => {
    const batter = readFileSync(new URL('../BatterModel.tsx', import.meta.url), 'utf8');
    const fielder = readFileSync(new URL('../FielderLayer.tsx', import.meta.url), 'utf8');
    const metro = readFileSync(new URL('../../../../metro.config.js', import.meta.url), 'utf8');
    assert.match(batter, /uniform\.id === 'METS'[\s\S]*?<MetsCap/);
    assert.match(fielder, /uniform\.id === 'METS'[\s\S]*?<MetsCap/);
    assert.match(batter, /head=\{\{ radius: head\.radius, position: head\.position \}\}/);
    assert.match(fielder, /radius: FIELDER_MESH_DIMENSIONS\.head\.radius/);
    assert.match(metro, /'glb'/);
  });
});
