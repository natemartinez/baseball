import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  BASEBALL_BAT_MODEL_BOUNDS,
  resolveBaseballBatFit,
} from '../baseballBatModel';
import { BAT_LENGTH_FT } from '../battingMath';

describe('Baseball bat GLB integration', () => {
  it('scales the GLB to the bat spec length and anchors the knob at the handle pivot', () => {
    const bounds = BASEBALL_BAT_MODEL_BOUNDS;
    const modelLength = bounds.max[1] - bounds.min[1];
    const fit = resolveBaseballBatFit(BAT_LENGTH_FT);
    assert.ok(Math.abs(fit.scale - BAT_LENGTH_FT / modelLength) < 1e-9);
    assert.ok(Math.abs(fit.scale * modelLength - BAT_LENGTH_FT) < 1e-9);
    assert.ok(
      Math.abs(fit.offsetY + bounds.min[1] * fit.scale) < 1e-9,
      'knob (min Y) should map to local Y = 0',
    );
    assert.ok(
      Math.abs(fit.offsetY + bounds.max[1] * fit.scale - BAT_LENGTH_FT) < 1e-9,
      'barrel tip (max Y) should map to the bat length along +Y',
    );
  });

  it('scales proportionally when the active bat length changes', () => {
    const base = resolveBaseballBatFit(BAT_LENGTH_FT);
    const custom = resolveBaseballBatFit(BAT_LENGTH_FT + 0.5);
    assert.ok(Math.abs(custom.scale - base.scale) > 1e-6);
    assert.ok(Math.abs(custom.offsetY - base.offsetY) > 1e-6);
    assert.equal(custom.lengthFt, BAT_LENGTH_FT + 0.5);
  });

  it('loads baseball-bat.glb once with GLTFLoader and platform asset resolvers', () => {
    const source = readFileSync(new URL('../BaseballBat.tsx', import.meta.url), 'utf8');
    const webAssetSource = readFileSync(new URL('../baseballBatAsset.web.ts', import.meta.url), 'utf8');
    const nativeAssetSource = readFileSync(new URL('../baseballBatAsset.native.ts', import.meta.url), 'utf8');
    assert.match(webAssetSource, /baseball-bat\.glb/);
    assert.match(nativeAssetSource, /require\('\.\.\/\.\.\/\.\.\/assets\/baseball-bat\.glb'\)/);
    assert.match(nativeAssetSource, /Asset\.fromModule/);
    assert.match(source, /GLTFLoader/);
    assert.match(source, /batScenePromise/);
    assert.match(source, /resolveBaseballBatFit\(lengthFt\)/);
  });

  it('renders the GLB bat in BattingLayer with procedural fallback', () => {
    const battingLayer = readFileSync(new URL('../BattingLayer.tsx', import.meta.url), 'utf8');
    const metro = readFileSync(new URL('../../../../metro.config.js', import.meta.url), 'utf8');
    assert.match(battingLayer, /<BaseballBat[\s\S]*?lengthFt=\{spec\.bat_length_ft\}[\s\S]*?fallback=/);
    assert.match(metro, /'glb'/);
  });
});
