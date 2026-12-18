import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  PITCHER_MODEL_SCALE,
  PITCHER_THROWING_SHOULDER_LOCAL,
  resolvePitcherThrowingShoulder,
} from '../pitcherRelease';
import { FIELDERS } from '../../../services/fielders';
import { FIELDER_MESH_DIMENSIONS } from '../FielderLayer';

describe('Pitcher throwing-shoulder release origin', () => {
  it('anchors to the pitcher mound and throwing shoulder for both hands', () => {
    const pitcher = FIELDERS.find((fielder) => fielder.id === 'P');
    assert.ok(pitcher);
    const right = resolvePitcherThrowingShoulder('R');
    const left = resolvePitcherThrowingShoulder('L');

    assert.equal(right[0], -left[0]);
    assert.ok(right[0] < 0, 'RHP throws from -x in scene space');
    assert.ok(left[0] > 0, 'LHP throws from +x in scene space');
    assert.equal(right[1], left[1]);
    assert.equal(right[2], left[2]);
    assert.ok(Math.abs(right[2] - -pitcher.y) < 0.05);
    assert.equal(
      Math.round(right[0] * 1000) / 1000,
      Math.round(-PITCHER_THROWING_SHOULDER_LOCAL.x * PITCHER_MODEL_SCALE * 1000) / 1000,
    );
  });

  it('sits below the helmet top and matches the fielder model scale', () => {
    const headTop =
      (FIELDER_MESH_DIMENSIONS.head.position[1] +
        FIELDER_MESH_DIMENSIONS.head.radius) *
      PITCHER_MODEL_SCALE;
    const shoulderY = resolvePitcherThrowingShoulder('R')[1];
    assert.ok(shoulderY < headTop);
    assert.ok(shoulderY > headTop * 0.55);
  });

  it('uses the same helper for live pitch and preview trail origins', () => {
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.match(screenSource, /const release = resolvePitcherThrowingShoulder\(pitcherHand\)/);
    assert.match(
      screenSource,
      /const previewRelease = resolvePitcherThrowingShoulder\(previewPitcherHand\)/,
    );
  });
});
