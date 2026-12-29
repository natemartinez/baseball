import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  BASE_1B_POS,
  BASE_2B_POS,
  BASE_3B_POS,
} from '../fieldGeometry';
import {
  BASE_ANCHOR_POSITIONS,
  RUNNER_STOP_OFFSET,
  buildRunnerPath,
  forwardBaseLegs,
  getRunnerIdlePosition,
  normalizeBaseId,
} from '../baserunningPath';

function horizontalDistance(a: [number, number, number], b: [number, number, number]) {
  return Math.hypot(b[0] - a[0], b[2] - a[2]);
}

function pointToSegmentDistance(
  p: [number, number, number],
  a: [number, number, number],
  b: [number, number, number],
) {
  const dx = b[0] - a[0];
  const dz = b[2] - a[2];
  const lenSq = dx * dx + dz * dz;
  if (lenSq <= 1e-9) return horizontalDistance(p, a);
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[2] - a[2]) * dz) / lenSq));
  return Math.hypot(p[0] - (a[0] + dx * t), p[2] - (a[2] + dz * t));
}

describe('baserunningPath', () => {
  it('normalizes backend base labels and expands forward legs', () => {
    assert.equal(normalizeBaseId('first'), 'FIRST');
    assert.equal(normalizeBaseId('2B'), 'SECOND');
    assert.equal(normalizeBaseId('3b'), 'THIRD');
    assert.equal(normalizeBaseId('HOME'), 'HOME');
    assert.deepEqual(forwardBaseLegs('FIRST', 'HOME'), [
      ['FIRST', 'SECOND'],
      ['SECOND', 'THIRD'],
      ['THIRD', 'HOME'],
    ]);
    assert.deepEqual(forwardBaseLegs('HOME', 'FIRST'), [['HOME', 'FIRST']]);
    assert.equal(forwardBaseLegs('HOME', 'HOME', true).length, 4);
  });

  it('uses the field geometry base coordinates as canonical anchors', () => {
    assert.deepEqual(BASE_ANCHOR_POSITIONS.FIRST, BASE_1B_POS);
    assert.deepEqual(BASE_ANCHOR_POSITIONS.SECOND, BASE_2B_POS);
    assert.deepEqual(BASE_ANCHOR_POSITIONS.THIRD, BASE_3B_POS);
    assert.deepEqual(BASE_ANCHOR_POSITIONS.HOME, [0, 0, 0]);
  });

  it('keeps the 1st-to-2nd path a straight 90-ft baseline', () => {
    const path = buildRunnerPath({ fromBase: 'FIRST', toBase: 'SECOND' });
    assert.equal(path.points.length, 2);
    assert.deepEqual(path.points[0], BASE_1B_POS);
    assert.deepEqual(path.points[1], BASE_2B_POS);
    assert.ok(Math.abs(path.totalLength - 90) < 0.05, `length ${path.totalLength}`);
    for (const t of [0.1, 0.25, 0.5, 0.75, 0.9]) {
      const sample = path.sampleAt(t);
      assert.ok(
        pointToSegmentDistance(sample.position, BASE_1B_POS, BASE_2B_POS) < 1e-6,
        `sample ${t} should stay on the straight base line`,
      );
    }
    const mid = path.sampleAt(0.5);
    assert.ok(mid.headingRad === mid.headingRad);
    assert.equal(mid.atEnd, false);
    assert.equal(path.sampleAt(1).atEnd, true);
  });

  it('expands FIRST -> HOME through second and third without cutting across the diamond', () => {
    const path = buildRunnerPath({ fromBase: 'FIRST', toBase: 'HOME' });
    assert.deepEqual(path.points[0], BASE_1B_POS);
    assert.deepEqual(path.points[path.points.length - 1], BASE_ANCHOR_POSITIONS.HOME);
    assert.ok(path.totalLength > 260 && path.totalLength < 280, `length ${path.totalLength}`);
    const nearSecond = path.points.some((p) => horizontalDistance(p, BASE_2B_POS) < 3.0);
    const nearThird = path.points.some((p) => horizontalDistance(p, BASE_3B_POS) < 3.0);
    assert.ok(nearSecond, 'path must pass by second base');
    assert.ok(nearThird, 'path must pass by third base');
    // Never pass near the mound at (0, -59).
    for (const point of path.points) {
      assert.ok(Math.hypot(point[0] - 0, point[2] - -59) > 45, 'path must not cross the mound');
    }
    for (const t of [0.25, 0.5, 0.75]) {
      const sample = path.sampleAt(t);
      assert.ok(Number.isFinite(sample.headingRad));
      assert.ok(sample.position[2] <= 1e-6, 'path stays on the playable side of home plate');
    }
  });

  it('supports a full home-run loop and out stops at the target bag', () => {
    const homeRun = buildRunnerPath({ fromBase: 'HOME', loop: true });
    assert.equal(homeRun.loop, true);
    assert.deepEqual(homeRun.points[0], BASE_ANCHOR_POSITIONS.HOME);
    assert.deepEqual(homeRun.points[homeRun.points.length - 1], BASE_ANCHOR_POSITIONS.HOME);
    assert.ok(homeRun.totalLength > 350, `home run loop length ${homeRun.totalLength}`);
    for (const base of [BASE_1B_POS, BASE_2B_POS, BASE_3B_POS]) {
      assert.ok(homeRun.points.some((p) => horizontalDistance(p, base) < 3.0));
    }

    const outAtHome = buildRunnerPath({ fromBase: 'THIRD', toBase: 'HOME' });
    assert.deepEqual(outAtHome.points[0], BASE_3B_POS);
    assert.deepEqual(outAtHome.points[outAtHome.points.length - 1], BASE_ANCHOR_POSITIONS.HOME);
  });

  it('provides a small idle stop offset away from the bag center', () => {
    assert.ok(RUNNER_STOP_OFFSET > 0);
    const idle = getRunnerIdlePosition('FIRST');
    assert.ok(horizontalDistance(idle, BASE_1B_POS) > 1.0);
    assert.ok(horizontalDistance(idle, BASE_1B_POS) <= RUNNER_STOP_OFFSET + 1e-6);
  });
});
