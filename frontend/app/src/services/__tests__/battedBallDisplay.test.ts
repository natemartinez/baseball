import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  isValidBattedBallTrace,
  resolveBattedBallTelemetryForDisplay,
} from '../battedBallValidation.ts';
import type { BattedBallTelemetry } from '../../types/api.ts';

const trace: BattedBallTelemetry = {
  exit_velocity_mph: 105,
  launch_angle_deg: 22,
  spray_angle_deg: -10,
  hang_time_s: 4.2,
  apex_height_ft: 82,
  distance_ft: 410,
  landing_x_ft: -60,
  landing_y_ft: 405,
  sample_count: 2,
  samples: [
    [0, 0, 3, 0],
    [-60, 405, 0, 4.2],
  ],
  model_version: 'test',
};

describe('Batted-ball display telemetry lifecycle', () => {
  it('hides metrics during pitch flight, reaction, resolving, and batted-ball flight', () => {
    for (const pitchPhase of ['IN_FLIGHT', 'RESOLVING', 'REACTING', 'BATTED_BALL'] as const) {
      assert.equal(
        resolveBattedBallTelemetryForDisplay({ pitchPhase, latestTrace: trace }),
        null,
        pitchPhase,
      );
    }
  });

  it('shows metrics only after the revealed result is IDLE', () => {
    assert.equal(
      resolveBattedBallTelemetryForDisplay({ pitchPhase: 'IDLE', latestTrace: trace }),
      trace,
    );
  });

  it('omits metrics when the latest pitch has no valid batted-ball trace', () => {
    assert.equal(
      resolveBattedBallTelemetryForDisplay({ pitchPhase: 'IDLE', latestTrace: null }),
      null,
    );
    assert.equal(
      resolveBattedBallTelemetryForDisplay({ pitchPhase: 'IDLE', latestTrace: { samples: [] } }),
      null,
    );
  });

  it('validates monotonic timestamps and optional collision events while allowing wall rebound distances', () => {
    const validWallCarom = {
      ...trace,
      samples: [
        [0, 0, 3, 0.0],
        [220, 270, 5.0, 2.2],
        [210, 258, 0.0, 4.2],
      ],
      events: [
        { t: 2.2, type: 'WALL_HIT', p: [220, 270, 5.0] },
        { t: 4.2, type: 'REST', p: [210, 258, 0.0] },
      ],
    };
    assert.equal(isValidBattedBallTrace(validWallCarom), true);

    const nonMonotonicTime = {
      ...trace,
      samples: [
        [0, 0, 3, 0.0],
        [50, 100, 10, 1.5],
        [80, 150, 0, 1.2],
      ],
    };
    assert.equal(isValidBattedBallTrace(nonMonotonicTime), false);

    const invalidEvents = {
      ...trace,
      events: [{ t: Number.NaN, type: 'WALL_HIT', p: [0, 0, 0] }],
    };
    assert.equal(isValidBattedBallTrace(invalidEvents), false);
  });
});
