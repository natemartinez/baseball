import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  resolveTrajectoryInterpolation,
  sampleBallScenePosition,
  sampleBallGroundTrajectory,
} from '../../camera/cameraShots';
import {
  buildTrajectoryCurvePoints,
  sampleBattedBallTrajectory,
} from '../battedBallTrajectory';
import type { TrajectoryEvent } from '../../../types/api';

describe('Batted Ball Trajectory Time-Aware Sampling', () => {
  it('resolves interpolation segment and alpha using sample timestamps', () => {
    // Segment 0->1 takes 0.5s (covers 60 ft), segment 1->2 takes 1.5s (covers next 40 ft)
    const samples: [number, number, number, number][] = [
      [0, 0, 3, 0.0],
      [0, 60, 0, 0.5],
      [0, 100, 0, 2.0],
    ];

    // At t = 0.25s (halfway through first segment in time):
    const res = resolveTrajectoryInterpolation(samples, 0.25, 2.0);
    assert.equal(res.index, 0);
    assert.equal(res.nextIndex, 1);
    assert.ok(Math.abs(res.alpha - 0.5) < 1e-4);

    // Ball position should be at y = 30 ft (Three.js Z = -30)
    const scenePos = sampleBallScenePosition(samples, 0.25, 2.0);
    assert.ok(Math.abs(scenePos[2] - (-30)) < 0.5);

    // Camera ground position should match ball ground position exactly
    const groundTraj = sampleBallGroundTrajectory(samples, 0.25, 2.0);
    assert.ok(Math.abs(groundTraj.groundPos[2] - (-30)) < 0.5);
  });

  it('falls back to uniform linear progress when 3D samples have no timestamps', () => {
    const legacySamples: [number, number, number][] = [
      [0, 0, 3],
      [0, 50, 10],
      [0, 100, 0],
    ];

    // At t = 1.0s of 2.0s duration (progress = 0.5):
    const res = resolveTrajectoryInterpolation(legacySamples, 1.0, 2.0);
    assert.equal(res.index, 1);
    assert.equal(res.nextIndex, 2);
    assert.equal(res.alpha, 0.0);

    const scenePos = sampleBallScenePosition(legacySamples, 1.0, 2.0);
    assert.equal(scenePos[2], -50);
  });

  it('safely locks to final sample at or beyond duration', () => {
    const samples: [number, number, number, number][] = [
      [0, 0, 3, 0.0],
      [0, 100, 0, 2.0],
    ];
    const res = resolveTrajectoryInterpolation(samples, 2.5, 2.0);
    assert.equal(res.index, 1);
    assert.equal(res.nextIndex, 1);
    assert.equal(res.alpha, 1.0);

    const scenePos = sampleBallScenePosition(samples, 2.5, 2.0);
    assert.equal(scenePos[2], -100);
  });

  it('uses event-aware Hermite spline for curved airborne arcs while breaking cleanly at WALL_HIT and TOUCHDOWN', () => {
    // Pure parabola z(t) = 3 + 40*t - 16*t^2 sampled at [0, 0.5, 1.0, 1.5]
    const airSamples: [number, number, number, number][] = [
      [0, 0, 3, 0.0],
      [0, 50, 19, 0.5],
      [0, 100, 27, 1.0],
      [0, 150, 27, 1.5],
    ];
    // At t = 0.25, linear midpoint would be 11.0 ft; parabola height is 12.0 ft
    const midAir = sampleBallScenePosition(airSamples, 0.25, 1.5);
    assert.ok(midAir[1] > 11.5, `Expected arched spline > 11.5 ft, got ${midAir[1]}`);
    assert.ok(Math.abs(midAir[1] - 12.0) < 0.05);

    // Wall carom: approaches y=350 at t=2.0, rebounds sharply inward to y=320 at t=3.0
    const wallSamples: [number, number, number, number][] = [
      [0, 0, 3, 0.0],
      [0, 180, 14, 1.0],
      [0, 350, 5, 2.0],
      [0, 320, 0, 3.0],
    ];
    const events: TrajectoryEvent[] = [
      { t: 2.0, type: 'WALL_HIT', p: [0, 350, 5] },
      { t: 3.0, type: 'REST', p: [0, 320, 0] },
    ];
    // Before and after wall hit, ball must never overshoot past the 350 ft wall face
    for (let t = 0.0; t <= 3.0; t += 0.05) {
      const sampled = sampleBattedBallTrajectory(wallSamples, t, 3.0, events);
      assert.ok(sampled.pos[1] <= 350.001, `Wall overshoot at t=${t}: y=${sampled.pos[1]}`);
      assert.ok(sampled.pos[2] >= 0.0, `Under-turf overshoot at t=${t}: z=${sampled.pos[2]}`);
    }

    const curvePts = buildTrajectoryCurvePoints(wallSamples, 3.0, events, 3);
    assert.ok(curvePts.length > wallSamples.length);
  });
});
