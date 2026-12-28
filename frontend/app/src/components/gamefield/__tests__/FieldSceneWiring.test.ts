import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { HIT_PRESETS, buildActiveBattedBallFromPreset } from '../../debug/hitPresets';
import { computeAllFielderPositions, statcastToScene } from '../fielderKinematics';
import { buildFielderProfiles } from '../FielderLayer';
import type { ActiveDefensePayload } from '../../../types/api';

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

    const statesAtStart = computeAllFielderPositions({
      activeFielderId: activeBall.fielderId,
      activeStartStatcast: activeBall.fielderStart,
      activeTargetStatcast: activeBall.interceptPoint,
      samples: activeBall.samples,
      events: activeBall.events,
      elapsedTime: 0.0,
      totalDuration: activeBall.hangTime,
      isFielded: activeBall.fielded,
      isGrounder: activeBall.isGrounder,
      fielderProfiles,
      throws: [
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
      ],
      fieldingRoles: {
        pursuer: { fielder_id: 'RF' },
        cutoff: { fielder_id: '2B', target: [72, 195], intended_base: '2B' },
        covers: { '2B': 'SS' },
      },
    });

    assert.equal(statesAtStart.size, 9);
    assert.deepEqual(statesAtStart.get('C')?.scenePos, statcastToScene(0, -2.5, 0));
    const cutoff = statesAtStart.get('2B');
    assert.ok(cutoff);
  });
});

