import { describe, it } from 'node:test';
import assert from 'node:assert';
import {
  HUD_MAX_SCALE,
  HUD_MIN_SCALE,
  computeHudScale,
} from '../hudScale.ts';

describe('computeHudScale', () => {
  it('stays at 1.0x up to 1080p and on mobile viewports', () => {
    assert.strictEqual(computeHudScale(1280, 720), HUD_MIN_SCALE);
    assert.strictEqual(computeHudScale(1920, 1080), HUD_MIN_SCALE);
    assert.strictEqual(computeHudScale(390, 844), HUD_MIN_SCALE);
    assert.strictEqual(computeHudScale(1024, 600), HUD_MIN_SCALE);
  });

  it('scales gently on 1440p, ultrawide, and caps at 2.0x on 4K+', () => {
    assert.ok(Math.abs(computeHudScale(2560, 1440) - 2560 / 1920) < 1e-6);
    assert.ok(Math.abs(computeHudScale(3440, 1440) - 1440 / 1080) < 1e-6);
    assert.strictEqual(computeHudScale(3840, 2160), HUD_MAX_SCALE);
    assert.strictEqual(computeHudScale(5120, 2455), HUD_MAX_SCALE);
  });

  it('caps extreme sizes and guards invalid inputs', () => {
    assert.strictEqual(computeHudScale(8000, 4500), HUD_MAX_SCALE);
    assert.strictEqual(computeHudScale(0, 720), HUD_MIN_SCALE);
    assert.strictEqual(computeHudScale(1280, NaN), HUD_MIN_SCALE);
    assert.strictEqual(computeHudScale(-100, 720), HUD_MIN_SCALE);
  });
});
