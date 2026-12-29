import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  normalizeBreakPower,
  pitchAcceleration,
  pitchPointAt,
  pitchVelocityAt,
  type PitchPath,
} from '../pitchPath';

function makePath(breakPower?: number): PitchPath {
  return {
    release: [-2.1, 5.9, -54.5],
    plate: [0.1, 2.5, 0],
    pfx: [18.2 / 12, 4.5 / 12],
    flightTime: 0.42,
    breakPower,
  };
}

function zeroBreakPath(path: PitchPath): PitchPath {
  return {
    release: path.release,
    plate: [
      path.plate[0] - path.pfx[0],
      path.plate[1] - path.pfx[1],
      path.plate[2],
    ],
    pfx: [0, 0],
    flightTime: path.flightTime,
    breakPower: path.breakPower,
  };
}

function assertClose(actual: number, expected: number, tolerance = 1e-7, message?: string) {
  assert.ok(
    Math.abs(actual - expected) <= tolerance,
    message ?? `expected ${actual} to be within ${tolerance} of ${expected}`,
  );
}

describe('PitchPath breakPower normalization', () => {
  it('defaults to quadratic and clamps valid powers to [2, 4]', () => {
    assert.equal(normalizeBreakPower(undefined), 2.0);
    assert.equal(normalizeBreakPower(Number.NaN), 2.0);
    assert.equal(normalizeBreakPower(Number.POSITIVE_INFINITY), 2.0);
    assert.equal(normalizeBreakPower(1.2), 2.0);
    assert.equal(normalizeBreakPower(2.6), 2.6);
    assert.equal(normalizeBreakPower(3.0), 3.0);
    assert.equal(normalizeBreakPower(9.0), 4.0);
  });

  it('keeps undefined breakPower behaviour identical to explicit 2.0', () => {
    const implicit = makePath(undefined);
    const quadratic = makePath(2.0);
    for (const u of [0, 0.25, 0.5, 0.75, 1]) {
      const time = implicit.flightTime * u;
      const a = pitchPointAt(time, implicit);
      const b = pitchPointAt(time, quadratic);
      assertClose(a.x, b.x, 1e-12);
      assertClose(a.y, b.y, 1e-12);
      assertClose(a.z, b.z, 1e-12);
      const va = pitchVelocityAt(time, implicit);
      const vb = pitchVelocityAt(time, quadratic);
      assertClose(va.x, vb.x, 1e-12);
      assertClose(va.y, vb.y, 1e-12);
      assertClose(va.z, vb.z, 1e-12);
    }
  });
});

describe('PitchPath late break', () => {
  it('keeps release and plate endpoints exact for every break power', () => {
    for (const power of [2.0, 2.6, 3.0, 4.0]) {
      for (const ivb of [4.5 / 12, -12 / 12]) {
        const path: PitchPath = { ...makePath(power), pfx: [18.2 / 12, ivb] };
        const release = pitchPointAt(0, path);
        assertClose(release.x, path.release[0], 1e-12);
        assertClose(release.y, path.release[1], 1e-12);
        assertClose(release.z, path.release[2], 1e-12);

        const end = pitchPointAt(path.flightTime, path);
        assertClose(end.x, path.plate[0], 1e-9);
        assertClose(end.y, path.plate[1], 1e-9);
        assertClose(end.z, path.plate[2], 1e-9);
      }
    }
  });

  it('separates by pfx * u^breakPower and applies less break at u = 0.6 for higher powers', () => {
    for (const power of [2.0, 2.6, 3.0]) {
      const path = makePath(power);
      const baselinePath = zeroBreakPath(path);
      for (const u of [0.25, 0.5, 0.6, 0.75, 1]) {
        const time = path.flightTime * u;
        const actual = pitchPointAt(time, path);
        const baseline = pitchPointAt(time, baselinePath);
        assertClose(actual.x - baseline.x, path.pfx[0] * Math.pow(u, power), 1e-9);
        assertClose(actual.y - baseline.y, path.pfx[1] * Math.pow(u, power), 1e-9);
        assertClose(actual.z - baseline.z, 0, 1e-9);
      }
    }

    const quadratic = makePath(2.0);
    const sweeper = makePath(3.0);
    const baseline = zeroBreakPath(quadratic);
    const u = 0.6;
    const quadraticBreak =
      pitchPointAt(quadratic.flightTime * u, quadratic).x -
      pitchPointAt(quadratic.flightTime * u, baseline).x;
    const sweeperBreak =
      pitchPointAt(sweeper.flightTime * u, sweeper).x -
      pitchPointAt(sweeper.flightTime * u, baseline).x;
    assertClose(quadraticBreak, (18.2 / 12) * 0.36, 1e-9);
    assertClose(sweeperBreak, (18.2 / 12) * 0.216, 1e-9);
    assert.ok(sweeperBreak < quadraticBreak * 0.7);
  });

  it('matches finite-difference velocities for non-quadratic break powers', () => {
    const h = 1e-5;
    for (const power of [2.6, 3.0]) {
      const path = makePath(power);
      for (const u of [0.25, 0.6, 0.9]) {
        const time = path.flightTime * u;
        const before = pitchPointAt(time - h, path);
        const after = pitchPointAt(time + h, path);
        const velocity = pitchVelocityAt(time, path);
        assertClose(velocity.x, (after.x - before.x) / (2 * h), 1e-4);
        assertClose(velocity.y, (after.y - before.y) / (2 * h), 1e-4);
        assertClose(velocity.z, (after.z - before.z) / (2 * h), 1e-4);
      }
    }
  });

  it('scales plate-side break velocity by the break power', () => {
    for (const power of [2.0, 2.6, 3.0]) {
      const path = makePath(power);
      const velocity = pitchVelocityAt(path.flightTime, path);
      const quadraticX =
        (path.plate[0] - path.pfx[0] - path.release[0] + 2 * path.pfx[0]) /
        path.flightTime;
      assertClose(
        velocity.x,
        (path.plate[0] - path.pfx[0] - path.release[0] +
          power * path.pfx[0]) /
          path.flightTime,
        1e-9,
      );
      if (power !== 2.0) {
        assert.ok(Math.abs(velocity.x - quadraticX) > 0.1);
      }
    }
  });

  it('evaluates time-varying acceleration for non-quadratic paths', () => {
    const h = 1e-4;
    for (const power of [2.6, 3.0]) {
      const path = makePath(power);
      for (const u of [0.3, 0.6, 0.9]) {
        const time = path.flightTime * u;
        const acceleration = pitchAcceleration(path, time);
        const before = pitchVelocityAt(time - h, path);
        const after = pitchVelocityAt(time + h, path);
        assertClose(acceleration.x, (after.x - before.x) / (2 * h), 1e-3);
        assertClose(acceleration.y, (after.y - before.y) / (2 * h), 1e-3);
        assertClose(acceleration.z, 0, 1e-12);
      }
    }
  });
});
