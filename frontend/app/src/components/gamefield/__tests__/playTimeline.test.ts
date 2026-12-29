import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  resolveFielderThrowTarget,
  resolvePlayBallPosition,
  resolvePlayEndTime,
  STATCAST_BASE_TARGETS,
} from '../playTimeline';
import type { BattedBallSample, ThrowTelemetry } from '../../../types/api';

const battedSamples: BattedBallSample[] = [
  [0, 0, 3, 0],
  [0, 60, 12, 0.5],
  [0, 100, 0, 1.0],
];

const throwOne: ThrowTelemetry = {
  thrower_id: 'CF',
  receiver_id: 'SS',
  target_base: '2B',
  throw_start_time_s: 1.3,
  ball_arrival_time_s: 2.2,
  samples: [
    [0, 100, 5, 1.3],
    [0, 113, 6, 1.75],
    [0, 127, 3, 2.2],
  ],
};

describe('playTimeline helpers', () => {
  it('prefers explicit play_end_time_s and falls back to last throw + settle', () => {
    assert.equal(
      resolvePlayEndTime({ hang_time_s: 1.0, play_end_time_s: 4.7, throws: [throwOne] }),
      4.7,
    );
    assert.equal(resolvePlayEndTime({ hang_time_s: 1.0, throws: [throwOne] }), 4.7);
    assert.equal(resolvePlayEndTime({ hang_time_s: 1.0, throws: [] }), 1.0);
  });

  it('holds the ball during the pre-throw transfer, then follows throw samples and settles at receiver', () => {
    const input = { samples: battedSamples, hangTime: 1.0, throws: [throwOne] };

    const beforeThrow = resolvePlayBallPosition(input, 1.1);
    assert.deepEqual(beforeThrow, [0, 100, 0]);

    const midThrow = resolvePlayBallPosition(input, 1.75);
    assert.deepEqual(midThrow, [0, 113, 6]);

    const atReceiver = resolvePlayBallPosition(input, 2.2);
    assert.deepEqual(atReceiver, [0, 127, 3]);

    const duringSettle = resolvePlayBallPosition(input, 4.5);
    assert.deepEqual(duringSettle, [0, 127, 3]);
  });

  it('returns batted-ball sample positions before hang time', () => {
    const input = { samples: battedSamples, hangTime: 1.0, throws: [throwOne] };
    const early = resolvePlayBallPosition(input, 0.0);
    assert.deepEqual(early, [0, 0, 3]);
  });

  it('resolves receiver target position from target_base when target_point is absent', () => {
    const target = resolveFielderThrowTarget('SS', [throwOne]);
    assert.ok(target);
    assert.deepEqual(target?.target, STATCAST_BASE_TARGETS['2B']);
    assert.equal(target?.throwStartTime, 1.3);
    assert.equal(target?.arrivalTime, 2.2);
    assert.equal(resolveFielderThrowTarget('1B', [throwOne]), null);
  });

  it('respects WALL_HIT event tangent breaks and arched flight in resolvePlayBallPosition', () => {
    const caromSamples: BattedBallSample[] = [
      [0, 0, 3, 0.0],
      [0, 175, 16, 1.0],
      [0, 350, 5, 2.0],
      [0, 320, 0, 3.0],
    ];
    const events = [
      { t: 2.0, type: 'WALL_HIT' as const, p: [0, 350, 5] as [number, number, number] },
      { t: 3.0, type: 'REST' as const, p: [0, 320, 0] as [number, number, number] },
    ];
    const preWall = resolvePlayBallPosition({ samples: caromSamples, hangTime: 3.0, events }, 1.5);
    const postWall = resolvePlayBallPosition({ samples: caromSamples, hangTime: 3.0, events }, 2.5);
    assert.ok(preWall[1] <= 350.0);
    assert.ok(postWall[1] < 350.0 && postWall[1] >= 320.0);
  });
});
