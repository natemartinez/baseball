import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import { pitchPointAt, type PitchPath } from '../pitchPath';
import {
  buildReferenceLineData,
  buildTaperedTrailGeometryData,
  buildZeroBreakPath,
  resolveShadowScale,
  resolveTunnelSeparation,
  samplePitchPath,
  taperFactorAt,
} from '../pitchTrailGeometry';

const FOUR_SEAM: PitchPath = {
  release: [-2.1, 5.9, -54.5],
  plate: [0.1, 2.5, 0],
  pfx: [-0.55, 1.2],
  flightTime: 0.4,
};

const KNUCKLE_CURVE: PitchPath = {
  release: [-1.9, 5.7, -54.5],
  plate: [-0.2, 1.7, 0],
  pfx: [-0.35, -1.0],
  flightTime: 0.44,
};

const LHP_SINKER: PitchPath = {
  release: [2.1, 5.8, -54.5],
  plate: [0, 2.2, 0],
  pfx: [0.8, 0.5],
  flightTime: 0.42,
};

const solidStyle = {
  widthFt: 0.16,
  linePattern: 'solid' as const,
  dashOnFt: 1.5,
  dashOffFt: 0.5,
};

const dottedStyle = {
  widthFt: 0.19,
  linePattern: 'dotted' as const,
  dashOnFt: 0.4,
  dashOffFt: 0.6,
};

function assertFiniteGeometry(data: {
  positions: Float32Array;
  indices: Uint16Array | Uint32Array;
}) {
  assert.equal(data.positions.length % 3, 0);
  assert.equal(data.indices.length % 3, 0);
  assert.ok(data.positions.length > 0);
  assert.ok(data.indices.length > 0);
  for (const value of data.positions) assert.ok(Number.isFinite(value));
  const vertexCount = data.positions.length / 3;
  for (const index of data.indices) {
    assert.ok(index >= 0 && index < vertexCount, `index ${index} out of range`);
  }
}

describe('Pitch trail zero-break reference math', () => {
  it('preserves the launch trajectory and separates by pfx * u^2 at every sample', () => {
    for (const path of [FOUR_SEAM, KNUCKLE_CURVE, LHP_SINKER]) {
      const zeroBreak = buildZeroBreakPath(path);
      assert.deepEqual(zeroBreak.release, path.release);
      assert.equal(zeroBreak.flightTime, path.flightTime);
      assert.deepEqual(zeroBreak.pfx, [0, 0]);
      assert.ok(Math.abs(zeroBreak.plate[0] - (path.plate[0] - path.pfx[0])) < 1e-12);
      assert.ok(Math.abs(zeroBreak.plate[1] - (path.plate[1] - path.pfx[1])) < 1e-12);
      assert.equal(zeroBreak.plate[2], path.plate[2]);

      for (const u of [0, 0.25, 0.5, 0.75, 1]) {
        const t = path.flightTime * u;
        const actual = pitchPointAt(t, path);
        const ghost = pitchPointAt(t, zeroBreak);
        assert.ok(Math.abs(actual.x - (ghost.x + path.pfx[0] * u * u)) < 1e-9);
        assert.ok(Math.abs(actual.y - (ghost.y + path.pfx[1] * u * u)) < 1e-9);
        assert.ok(Math.abs(actual.z - ghost.z) < 1e-9);
      }
    }
  });

  it('meets the real pitch at release and reaches the full pfx offset at the plate', () => {
    const zeroBreak = buildZeroBreakPath(KNUCKLE_CURVE);
    const release = pitchPointAt(0, KNUCKLE_CURVE);
    const ghostRelease = pitchPointAt(0, zeroBreak);
    assert.ok(Math.hypot(release.x - ghostRelease.x, release.y - ghostRelease.y, release.z - ghostRelease.z) < 1e-12);

    const plate = pitchPointAt(KNUCKLE_CURVE.flightTime, KNUCKLE_CURVE);
    const ghostPlate = pitchPointAt(KNUCKLE_CURVE.flightTime, zeroBreak);
    assert.ok(Math.abs(plate.x - ghostPlate.x - KNUCKLE_CURVE.pfx[0]) < 1e-9);
    assert.ok(Math.abs(plate.y - ghostPlate.y - KNUCKLE_CURVE.pfx[1]) < 1e-9);
    assert.ok(ghostPlate.y > plate.y, 'negative IVB curve must finish below its zero-break path');
  });

  it('preserves non-quadratic breakPower and separates by pfx * u^breakPower', () => {
    for (const breakPower of [2.6, 3.0]) {
      const path: PitchPath = { ...KNUCKLE_CURVE, breakPower };
      const zeroBreak = buildZeroBreakPath(path);
      assert.equal(zeroBreak.breakPower, breakPower);
      for (const u of [0.25, 0.5, 0.6, 0.75, 1]) {
        const time = path.flightTime * u;
        const actual = pitchPointAt(time, path);
        const ghost = pitchPointAt(time, zeroBreak);
        const breakU = Math.pow(u, breakPower);
        assert.ok(Math.abs(actual.x - (ghost.x + path.pfx[0] * breakU)) < 1e-9);
        assert.ok(Math.abs(actual.y - (ghost.y + path.pfx[1] * breakU)) < 1e-9);
        assert.ok(Math.abs(actual.z - ghost.z) < 1e-9);
      }
    }
  });

  it('treats an already zero-break path as its own baseline', () => {
    const flat: PitchPath = { ...FOUR_SEAM, pfx: [0, 0] };
    const zeroBreak = buildZeroBreakPath(flat);
    assert.deepEqual(zeroBreak.plate, flat.plate);
    for (const u of [0, 0.5, 1]) {
      const a = pitchPointAt(flat.flightTime * u, flat);
      const b = pitchPointAt(flat.flightTime * u, zeroBreak);
      assert.ok(Math.abs(a.x - b.x) < 1e-12);
      assert.ok(Math.abs(a.y - b.y) < 1e-12);
      assert.ok(Math.abs(a.z - b.z) < 1e-12);
    }
  });

  it('samples the requested fixed count with matching endpoints', () => {
    const samples = samplePitchPath(FOUR_SEAM, 32);
    assert.equal(samples.length, 32);
    assert.deepEqual(samples[0], pitchPointAt(0, FOUR_SEAM));
    assert.deepEqual(samples[31], pitchPointAt(FOUR_SEAM.flightTime, FOUR_SEAM));
  });

  it('computes tunnel separation between two real paths at matching flight progress', () => {
    const separation = resolveTunnelSeparation(KNUCKLE_CURVE, FOUR_SEAM, 1);
    const a = pitchPointAt(KNUCKLE_CURVE.flightTime, KNUCKLE_CURVE);
    const b = pitchPointAt(FOUR_SEAM.flightTime, FOUR_SEAM);
    assert.ok(Math.abs(separation.x - (a.x - b.x)) < 1e-9);
    assert.ok(Math.abs(separation.y - (a.y - b.y)) < 1e-9);
    assert.ok(Math.abs(separation.z - (a.z - b.z)) < 1e-9);
  });
});

describe('Tapered trail and reference line geometry', () => {
  it('tapers monotonically from release to plate within style bounds', () => {
    assert.ok(taperFactorAt(0) >= 0.45);
    assert.ok(taperFactorAt(0.55) >= 0.45);
    assert.ok(taperFactorAt(0.7) > taperFactorAt(0.55));
    assert.ok(taperFactorAt(0.9) > taperFactorAt(0.7));
    assert.ok(Math.abs(taperFactorAt(1) - 1) < 1e-12);
    assert.ok(taperFactorAt(1.5) <= 1);
    assert.ok(taperFactorAt(-1) >= 0.45);
  });

  it('builds a finite tapered solid trail with fixed radial topology', () => {
    const samples = samplePitchPath(KNUCKLE_CURVE, 40);
    const data = buildTaperedTrailGeometryData(samples, solidStyle);
    assertFiniteGeometry(data);
    assert.equal(data.radialSegments, 6);
    assert.equal(data.positions.length, samples.length * 6 * 3);
    assert.ok(data.indices.length > 0);

    const center = samples[0];
    let firstRingRadius = 0;
    for (let vertex = 0; vertex < 6; vertex += 1) {
      const offset = vertex * 3;
      firstRingRadius = Math.max(
        firstRingRadius,
        Math.hypot(
          data.positions[offset] - center.x,
          data.positions[offset + 1] - center.y,
          data.positions[offset + 2] - center.z,
        ),
      );
    }
    const finalCenter = samples[samples.length - 1];
    let lastRingRadius = 0;
    const lastRingStart = (samples.length - 1) * 6 * 3;
    for (let vertex = 0; vertex < 6; vertex += 1) {
      const offset = lastRingStart + vertex * 3;
      lastRingRadius = Math.max(
        lastRingRadius,
        Math.hypot(
          data.positions[offset] - finalCenter.x,
          data.positions[offset + 1] - finalCenter.y,
          data.positions[offset + 2] - finalCenter.z,
        ),
      );
    }
    const expectedMaxRadius = solidStyle.widthFt * 0.5;
    assert.ok(Math.abs(lastRingRadius - expectedMaxRadius) < 1e-4);
    assert.ok(firstRingRadius < lastRingRadius * 0.6);
  });

  it('splits non-solid styles into multiple merged on-runs', () => {
    const samples = samplePitchPath(KNUCKLE_CURVE, 40);
    const solid = buildTaperedTrailGeometryData(samples, solidStyle);
    const dotted = buildTaperedTrailGeometryData(samples, dottedStyle);
    assertFiniteGeometry(dotted);
    assert.ok(dotted.positions.length !== solid.positions.length);
    assert.ok(dotted.indices.length > 0);
  });

  it('builds static reference lines with matching endpoints and dashed gaps', () => {
    const ghost = buildZeroBreakPath(KNUCKLE_CURVE);
    const solid = buildReferenceLineData(ghost, { sampleCount: 32, dashed: false });
    assert.equal(solid.positions.length, 31 * 6);
    assert.ok(Math.abs(solid.positions[0] - ghost.release[0]) < 1e-5);
    assert.ok(Math.abs(solid.positions[1] - ghost.release[1]) < 1e-5);
    assert.ok(Math.abs(solid.positions[2] - ghost.release[2]) < 1e-5);
    const solidEnd = pitchPointAt(ghost.flightTime, ghost);
    assert.ok(Math.abs(solid.positions[solid.positions.length - 3] - solidEnd.x) < 1e-5);
    assert.ok(Math.abs(solid.positions[solid.positions.length - 2] - solidEnd.y) < 1e-5);
    assert.ok(Math.abs(solid.positions[solid.positions.length - 1] - solidEnd.z) < 1e-5);

    const dashed = buildReferenceLineData(ghost, {
      sampleCount: 32,
      dashed: true,
      dashOnFt: 1.2,
      dashOffFt: 0.8,
    });
    assert.ok(dashed.positions.length % 6 === 0);
    assert.ok(dashed.segmentCount > 4);
    assert.ok(dashed.positions.length > solid.positions.length / 3);
    let totalDashLength = 0;
    for (let index = 0; index < dashed.positions.length; index += 6) {
      totalDashLength += Math.hypot(
        dashed.positions[index + 3] - dashed.positions[index],
        dashed.positions[index + 4] - dashed.positions[index + 1],
        dashed.positions[index + 5] - dashed.positions[index + 2],
      );
    }
    const fullLength = 59.5;
    assert.ok(totalDashLength > fullLength * 0.5 && totalDashLength < fullLength);
    for (const value of dashed.positions) assert.ok(Number.isFinite(value));
  });

  it('keeps drop shadow scale finite and bounded across ball heights', () => {
    assert.ok(Math.abs(resolveShadowScale(0) - 1.15) < 1e-12);
    assert.ok(Math.abs(resolveShadowScale(5) - 0.75) < 1e-12);
    assert.ok(resolveShadowScale(20) >= 0.4);
    assert.ok(resolveShadowScale(20) <= 0.45);
    assert.ok(Number.isFinite(resolveShadowScale(5.9)));
  });
});
