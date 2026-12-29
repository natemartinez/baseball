import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type { BattedBallTelemetry } from '../api';
import type { ActiveBattedBallData } from '../../components/gamefield/types';

describe('Fielding Telemetry Type Contract', () => {
  it('accepts enriched backend fielding telemetry', () => {
    const rawTrace: BattedBallTelemetry = {
      exit_velocity_mph: 98.4,
      launch_angle_deg: 16.5,
      spray_angle_deg: -18.2,
      hang_time_s: 3.42,
      apex_height_ft: 32.1,
      distance_ft: 268.4,
      landing_x_ft: -83.7,
      landing_y_ft: 255.0,
      sample_count: 20,
      samples: [
        [0.0, 0.0, 3.0, 0.0],
        [-83.7, 255.0, 0.0, 3.42],
      ],
      fielded: true,
      fielder_id: 'LF',
      fielder_name: 'Alex Verdugo',
      fielding_type: 'GROUND_SCOOP',
      fielder_start: [-115.0, 255.0],
      intercept_point: [-83.7, 255.0, 0.0],
      model_version: 'calibrated-projectile-v1',
    };

    assert.equal(rawTrace.fielded, true);
    assert.equal(rawTrace.fielder_id, 'LF');
    assert.equal(rawTrace.fielding_type, 'GROUND_SCOOP');
    assert.deepEqual(rawTrace.fielder_start, [-115.0, 255.0]);
    assert.deepEqual(rawTrace.intercept_point, [-83.7, 255.0, 0.0]);
  });

  it('maps raw telemetry to ActiveBattedBallData with camelCase properties', () => {
    const rawTrace: BattedBallTelemetry = {
      exit_velocity_mph: 102.0,
      launch_angle_deg: 24.0,
      spray_angle_deg: 0.0,
      hang_time_s: 3.85,
      apex_height_ft: 45.0,
      distance_ft: 325.0,
      landing_x_ft: 0.0,
      landing_y_ft: 325.0,
      sample_count: 20,
      samples: [[0, 0, 3, 0], [0, 325, 3.5, 3.85]],
      fielded: true,
      fielder_id: 'CF',
      fielder_name: 'Aaron Judge',
      fielding_type: 'ROUTINE_FLY_CATCH',
      fielder_start: [0.0, 335.0],
      intercept_point: [0.0, 325.0, 3.5],
      model_version: 'calibrated-projectile-v1',
    };

    const activeBall: ActiveBattedBallData = {
      id: 'batted-1',
      hangTime: rawTrace.hang_time_s,
      samples: rawTrace.samples,
      landingPos: [rawTrace.landing_x_ft, 0, -rawTrace.landing_y_ft],
      fielded: rawTrace.fielded,
      fielderId: rawTrace.fielder_id,
      fielderName: rawTrace.fielder_name,
      fieldingType: rawTrace.fielding_type,
      fielderStart: rawTrace.fielder_start,
      interceptPoint: rawTrace.intercept_point,
    };

    assert.equal(activeBall.fielded, true);
    assert.equal(activeBall.fielderId, 'CF');
    assert.equal(activeBall.fieldingType, 'ROUTINE_FLY_CATCH');
    assert.deepEqual(activeBall.fielderStart, [0.0, 335.0]);
    assert.deepEqual(activeBall.interceptPoint, [0.0, 325.0, 3.5]);
  });

  it('supports optional trajectory events and contact spin metadata on wire and scene models', () => {
    const rawTrace: BattedBallTelemetry = {
      exit_velocity_mph: 112.0,
      launch_angle_deg: 11.0,
      spray_angle_deg: 40.0,
      hang_time_s: 4.8,
      apex_height_ft: 28.0,
      distance_ft: 342.0,
      landing_x_ft: 220.0,
      landing_y_ft: 262.0,
      sample_count: 3,
      samples: [
        [0, 0, 3, 0],
        [224, 268, 4.2, 2.3],
        [218, 261, 0, 4.8],
      ],
      events: [
        { t: 2.3, type: 'WALL_HIT', p: [224, 268, 4.2] },
        { t: 4.8, type: 'REST', p: [218, 261, 0] },
      ],
      backspin_rpm: 1150,
      sidespin_rpm: 820,
      model_version: '3d-collision-v1',
    };

    const activeBall: ActiveBattedBallData = {
      id: 'batted-wall-1',
      hangTime: rawTrace.hang_time_s,
      samples: rawTrace.samples,
      events: rawTrace.events,
      backspinRpm: rawTrace.backspin_rpm,
      sidespinRpm: rawTrace.sidespin_rpm,
    };

    assert.equal(activeBall.events?.length, 2);
    assert.equal(activeBall.events?.[0].type, 'WALL_HIT');
    assert.equal(activeBall.backspinRpm, 1150);
    assert.equal(activeBall.sidespinRpm, 820);
  });
});

