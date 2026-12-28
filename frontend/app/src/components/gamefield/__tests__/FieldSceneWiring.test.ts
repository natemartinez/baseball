import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { HIT_PRESETS, buildActiveBattedBallFromPreset } from '../../debug/hitPresets';
import { computeAllFielderPositions, statcastToScene } from '../fielderKinematics';
import { buildFielderProfiles } from '../FielderLayer';
import type {
  ActiveDefensePayload,
  FieldingRolesTelemetry,
  ThrowTelemetry,
} from '../../../types/api';

describe('FieldScene & Hit Presets End-to-End Choreography Wiring', () => {
  it('wires all hit presets into dynamic fielder pursuit models without errors', () => {
    for (const preset of HIT_PRESETS) {
      const activeBall = buildActiveBattedBallFromPreset(preset, 100);

      // Verify at t = 0
      const startPositions = computeAllFielderPositions({
        activeFielderId: activeBall.fielderId,
        activeStartStatcast: activeBall.fielderStart,
        activeTargetStatcast: activeBall.interceptPoint,
        elapsedTime: 0.0,
        totalDuration: activeBall.hangTime,
      });

      assert.equal(startPositions.size, 9);

      if (activeBall.fielderId && activeBall.fielderStart) {
        const activeFielder = startPositions.get(activeBall.fielderId);
        assert.ok(activeFielder);
        assert.deepEqual(
          activeFielder.scenePos,
          statcastToScene(activeBall.fielderStart[0], activeBall.fielderStart[1], 0.0),
        );
      }

      // Verify at t = hangTime
      const endPositions = computeAllFielderPositions({
        activeFielderId: activeBall.fielderId,
        activeStartStatcast: activeBall.fielderStart,
        activeTargetStatcast: activeBall.interceptPoint,
        elapsedTime: activeBall.hangTime,
        totalDuration: activeBall.hangTime,
      });

      assert.equal(endPositions.size, 9);

      if (activeBall.fielderId && activeBall.interceptPoint) {
        const activeFielder = endPositions.get(activeBall.fielderId);
        assert.ok(activeFielder);
        assert.equal(activeFielder.isArrived, true);
        assert.deepEqual(
          activeFielder.scenePos,
          statcastToScene(activeBall.interceptPoint[0], activeBall.interceptPoint[1], 0.0),
        );
      }
    }
  });

  it('wires activeDefense profiles, throws, and fieldingRoles across full playEndTime', () => {
    const activeDefense: ActiveDefensePayload = {
      alignment: 'NO_DOUBLES',
      alignment_reason: 'Test',
      fielders: {
        RF: {
          position_id: 'RF',
          player_id: 9,
          player_name: 'RF',
          x: 135,
          y: 285,
          depth_ft: 315,
          sprint_speed_fps: 28.5,
        },
        '2B': {
          position_id: '2B',
          player_id: 4,
          player_name: '2B',
          x: 45,
          y: 115,
          depth_ft: 123,
          sprint_speed_fps: 27.5,
        },
      },
      catcher: {
        position_id: 'C',
        player_id: 2,
        player_name: 'C',
        x: 0,
        y: -2.5,
        depth_ft: 2.5,
        sprint_speed_fps: 24.0,
      },
    };
    const fielderProfiles = buildFielderProfiles(activeDefense);
    const preset = HIT_PRESETS.find((p) => p.id === 'fly_ball_rf')!;
    const activeBall = buildActiveBattedBallFromPreset(preset, 101);

    const throws: ThrowTelemetry[] = [
      {
        thrower_id: 'RF',
        receiver_id: '2B',
        target_base: '2B',
        target_point: [72, 195, 3],
        is_cutoff: true,
        throw_start_time_s: 5.0,
        ball_arrival_time_s: 6.1,
        samples: [
          [137.4, 308.6, 4.0, 5.0],
          [72.0, 195.0, 3.0, 6.1],
        ],
      },
    ];
    const fieldingRoles: FieldingRolesTelemetry = {
      pursuer: 'RF',
      cutoff: { fielder_id: '2B', target: [72, 195], intended_base: '2B' },
      covers: { '2B': { fielder_id: 'SS', target: [0.0, 127.3] } },
    };

    const queryAt = (elapsedTime: number) =>
      computeAllFielderPositions({
        activeFielderId: activeBall.fielderId,
        activeStartStatcast: activeBall.fielderStart,
        activeTargetStatcast: activeBall.interceptPoint,
        samples: activeBall.samples,
        events: activeBall.events,
        elapsedTime,
        totalDuration: activeBall.hangTime,
        isFielded: activeBall.fielded,
        isGrounder: activeBall.isGrounder,
        fielderProfiles,
        throws,
        fieldingRoles,
      });

    const statesAtStart = queryAt(0.0);
    assert.equal(statesAtStart.size, 9);
    assert.deepEqual(statesAtStart.get('C')?.scenePos, statcastToScene(0, -2.5, 0));
    const cutoffStart = statesAtStart.get('2B')!;
    const coverStart = statesAtStart.get('SS')!;
    assert.deepEqual(cutoffStart.scenePos, statcastToScene(45, 115, 0));

    const distTo = (pos: [number, number, number], x: number, y: number) =>
      Math.hypot(pos[0] - x, -pos[2] - y);

    // Mid-flight: cutoff 2B moves toward [72, 195] and cover SS moves toward [0.0, 127.3]
    const statesMidFlight = queryAt(2.0);
    const cutoffMid = statesMidFlight.get('2B')!;
    const coverMid = statesMidFlight.get('SS')!;
    assert.ok(
      distTo(cutoffMid.scenePos, 72, 195) < distTo(cutoffStart.scenePos, 72, 195) - 5.0,
      'Expected cutoff 2B to advance significantly during flight',
    );
    assert.ok(
      distTo(coverMid.scenePos, 0.0, 127.3) < distTo(coverStart.scenePos, 0.0, 127.3) - 5.0,
      'Expected cover SS to advance significantly toward 2B bag during flight',
    );

    // During relay throw (t >= throw_start_time_s = 5.0): cutoff & cover arrive and RF pivots toward cutoff
    const statesRelay = queryAt(5.5);
    const cutoffRelay = statesRelay.get('2B')!;
    const coverRelay = statesRelay.get('SS')!;
    const rfRelay = statesRelay.get('RF')!;
    assert.ok(
      distTo(cutoffRelay.scenePos, 72, 195) < 0.5,
      `Expected cutoff 2B at [72, 195] during relay, got dist=${distTo(cutoffRelay.scenePos, 72, 195).toFixed(2)}`,
    );
    assert.ok(
      distTo(coverRelay.scenePos, 0.0, 127.3) < 0.5,
      `Expected cover SS at [0.0, 127.3] during relay, got dist=${distTo(coverRelay.scenePos, 0.0, 127.3).toFixed(2)}`,
    );
    const expectedRfHeading = Math.atan2(72 - 137.4, -195 - (-308.6));
    assert.ok(Math.abs(rfRelay.headingAngle - expectedRfHeading) < 1e-4);
    assert.notEqual(rfRelay.phase, 'CATCHING');
  });
});

