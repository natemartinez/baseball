import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  DEFAULT_SHOW_RESPONSIBILITY_RINGS,
  FIELDER_MESH_DIMENSIONS,
  FIELDER_MODEL_SCALE,
  buildFielderProfiles,
  resolveBaselineFielderPosition,
  resolveFielderRotationTarget,
  shouldRenderCatcherMesh,
  shouldRenderResponsibilityRing,
} from '../FielderLayer';
import type { ActiveDefensePayload } from '../../../types/api';
import { CATCH_INDICATOR_DIMENSIONS } from '../CatchIndicator';
import {
  statcastToScene,
  computeFielderPursuit,
  getCatchVisualProfile,
  computeAllFielderPositions,
} from '../fielderKinematics';
import { DEFAULT_BATTED_BALL_RADIUS, type ActiveBattedBallData } from '../types';

describe('FielderLayer Animation Logic & Transitions', () => {
  it('correctly tracks active fielder target across ball lifecycle', () => {
    const ball: ActiveBattedBallData = {
      id: 'hit-test',
      hangTime: 3.2,
      samples: [[0, 0, 3, 0], [40, 280, 0, 3.2]],
      fielded: true,
      fielderId: 'RF',
      fieldingType: 'RUNNING_CATCH',
      fielderStart: [122.0, 268.0],
      interceptPoint: [40.0, 280.0, 4.2],
    };

    // At t=0: RF is at start position
    const atStart = computeFielderPursuit({
      startStatcast: ball.fielderStart!,
      targetStatcast: ball.interceptPoint!,
      elapsedTime: 0.0,
      totalDuration: ball.hangTime,
    });
    assert.deepEqual(atStart.currentScenePos, statcastToScene(122.0, 268.0, 0.0));
    assert.equal(atStart.isArrived, false);

    // At t=3.2: RF has arrived at intercept point
    const atEnd = computeFielderPursuit({
      startStatcast: ball.fielderStart!,
      targetStatcast: ball.interceptPoint!,
      elapsedTime: 3.2,
      totalDuration: ball.hangTime,
    });
    assert.deepEqual(atEnd.currentScenePos, statcastToScene(40.0, 280.0, 0.0));
    assert.equal(atEnd.isArrived, true);
  });

  it('suppresses catch indicator when ball is unfielded', () => {
    const unfieldedBall: ActiveBattedBallData = {
      id: 'gap-double',
      hangTime: 4.5,
      samples: [[0, 0, 3, 0], [80, 310, 0, 4.5]],
      fielded: false,
      fielderId: null,
      fieldingType: 'UNFIELDED',
    };

    const profile = getCatchVisualProfile(unfieldedBall.fieldingType);
    assert.equal(profile.isCaught, false);
    assert.equal(profile.showRing, false);
  });

  it('handles seamless return transition to baseline positions when ball is null', () => {
    // When ball clears, fielders should be computed at baseline
    const positions = computeAllFielderPositions({
      activeFielderId: null,
      activeStartStatcast: null,
      activeTargetStatcast: null,
      elapsedTime: 0.0,
      totalDuration: 1.0,
    });

    assert.equal(positions.size, 9);
    const cf = positions.get('CF');
    assert.ok(cf);
    assert.deepEqual(cf.scenePos, [0.0, 0.0, -335.0]);
    assert.equal(cf.isPursuing, false);
  });

  it('scales 3D fielder mesh dimensions proportionally without joint clipping', () => {
    assert.equal(FIELDER_MODEL_SCALE, 0.72);
    assert.equal(DEFAULT_SHOW_RESPONSIBILITY_RINGS, false);
    assert.equal(shouldRenderResponsibilityRing(), false);
    assert.equal(shouldRenderResponsibilityRing(false), false);
    assert.equal(shouldRenderResponsibilityRing(true), true);

    const { torso, head, visor, glove } = FIELDER_MESH_DIMENSIONS;
    assert.equal(torso.position[1], torso.height / 2);
    assert.ok(torso.radiusBottom < 0.7);
    const torsoTop = torso.height;
    const headBottom = head.position[1] - head.radius;
    assert.ok(headBottom >= torsoTop - 0.08 && headBottom <= torsoTop + 0.02);
    const scaledHeight = (head.position[1] + head.radius) * FIELDER_MODEL_SCALE;
    assert.ok(scaledHeight >= 3.8 && scaledHeight <= 4.3);
    assert.ok(torso.radiusBottom * 2 * FIELDER_MODEL_SCALE < 0.95);
    assert.ok(visor.position[2] < head.radius && visor.position[2] + visor.size[2] / 2 > head.radius);
    assert.ok(head.radius * FIELDER_MODEL_SCALE > DEFAULT_BATTED_BALL_RADIUS);
    assert.ok(glove.position[0] >= torso.radiusBottom - 0.05);
  });

  it('scales CatchIndicator rings and beacon to match compact fielders', () => {
    assert.equal(CATCH_INDICATOR_DIMENSIONS.ringInner, 2.0);
    assert.equal(CATCH_INDICATOR_DIMENSIONS.ringOuter, 2.6);
    assert.equal(CATCH_INDICATOR_DIMENSIONS.pulseInner, 2.6);
    assert.equal(CATCH_INDICATOR_DIMENSIONS.pulseOuter, 3.2);
    assert.equal(CATCH_INDICATOR_DIMENSIONS.beaconRadius, 0.4);
    assert.equal(CATCH_INDICATOR_DIMENSIONS.beaconY, 1.25);

    assert.ok(CATCH_INDICATOR_DIMENSIONS.ringInner > 0);
    assert.ok(CATCH_INDICATOR_DIMENSIONS.ringInner < CATCH_INDICATOR_DIMENSIONS.ringOuter);
    assert.ok(CATCH_INDICATOR_DIMENSIONS.ringOuter <= CATCH_INDICATOR_DIMENSIONS.pulseInner);
    assert.ok(CATCH_INDICATOR_DIMENSIONS.pulseInner < CATCH_INDICATOR_DIMENSIONS.pulseOuter);
    assert.ok(CATCH_INDICATOR_DIMENSIONS.beaconY - CATCH_INDICATOR_DIMENSIONS.beaconRadius > 0.5);
  });

  it('hides the Catcher mesh in batter PITCH camera POV and shows it during batted-ball play', () => {
    assert.equal(shouldRenderCatcherMesh(null, 'PITCH'), false);
    assert.equal(shouldRenderCatcherMesh(null, null), false);
    const ball: ActiveBattedBallData = {
      id: 'batted-1',
      hangTime: 2.5,
      samples: [[0, 0, 3, 0], [0, -15, 0, 2.5]],
      isGrounder: false,
      landingPos: [0, 0, 15],
      launchAngle: 70,
      apexHeight: 45,
      distance: 15,
    };
    assert.equal(shouldRenderCatcherMesh(ball, 'PITCH'), false);
    assert.equal(shouldRenderCatcherMesh(ball, 'TRACKING'), true);
    assert.equal(shouldRenderCatcherMesh(ball, 'GROUNDER'), true);
  });

  it('builds fielderProfiles including catcher under key C and handles missing activeDefense', () => {
    assert.deepEqual(buildFielderProfiles(null), {});
    assert.deepEqual(buildFielderProfiles(undefined), {});

    const activeDefense: ActiveDefensePayload = {
      alignment: 'NO_DOUBLES',
      alignment_reason: 'Late inning lead',
      fielders: {
        CF: {
          position_id: 'CF',
          player_id: 10,
          player_name: 'Center',
          x: 0,
          y: 360,
          depth_ft: 360,
          sprint_speed_fps: 29.8,
        },
        SS: {
          position_id: 'SS',
          player_id: 6,
          player_name: 'Short',
          x: -38,
          y: 122,
          depth_ft: 127.8,
          sprint_speed_fps: 28.4,
        },
      },
      catcher: {
        position_id: 'C',
        player_id: 2,
        player_name: 'Catcher',
        x: 0,
        y: -3.2,
        depth_ft: 3.2,
        sprint_speed_fps: 24.5,
      },
    };

    const profiles = buildFielderProfiles(activeDefense);
    assert.equal(profiles.CF.y, 360);
    assert.equal(profiles.SS.x, -38);
    assert.equal(profiles.C.player_name, 'Catcher');
    assert.equal(profiles.C.y, -3.2);
  });

  it('aligns baseline fielder positions from fielderProfiles and falls back cleanly', () => {
    const profiles = buildFielderProfiles({
      alignment: 'PULL_SHADE',
      alignment_reason: 'Pull hitter',
      fielders: {
        CF: {
          position_id: 'CF',
          player_id: 10,
          player_name: 'Center',
          x: 0.0,
          y: 350.0,
          depth_ft: 350.0,
        },
        '3B': {
          position_id: '3B',
          player_id: 5,
          player_name: 'Third',
          x: Number.NaN,
          y: 82.0,
          depth_ft: 82.0,
        },
      },
    });

    assert.deepEqual(
      resolveBaselineFielderPosition({ id: 'CF', x: -5, y: 335 }, profiles),
      [0.0, 350.0],
    );
    assert.deepEqual(
      resolveBaselineFielderPosition({ id: '3B', x: -60.5, y: 78.1 }, profiles),
      [-60.5, 82.0],
    );
    assert.deepEqual(
      resolveBaselineFielderPosition({ id: 'RF', x: 122, y: 268 }, profiles),
      [122, 268],
    );
  });

  it('wires fielderProfiles, throws, and fieldingRoles into computeAllFielderPositions without post-throw linear lerp', () => {
    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../FielderLayer.tsx'), 'utf8');

    assert.equal(source.includes('resolveFielderThrowTarget'), false);
    assert.match(source, /fielderProfiles/);
    assert.match(source, /throws:\s*activeBattedBall\.throws/);
    assert.match(source, /fieldingRoles:\s*activeBattedBall\.fieldingRoles/);
  });

  it('preserves pursuer throw-release pivot heading in FielderLayer rotation logic and keeps group position imperatively owned', () => {
    const throws = [
      {
        thrower_id: 'RF',
        receiver_id: '2B',
        target_base: '2B',
        target_point: [72.0, 195.0, 3.0] as [number, number, number],
        is_cutoff: true,
        throw_start_time_s: 4.8,
        ball_arrival_time_s: 5.9,
        samples: [
          [137.4, 308.6, 5.0, 4.8] as [number, number, number, number],
          [72.0, 195.0, 3.0, 5.9] as [number, number, number, number],
        ],
      },
    ];
    const hangTime = 4.62;
    const statesPostRelease = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: 4.8,
      totalDuration: hangTime,
      isFielded: true,
      throws,
    });
    const rfPostRelease = statesPostRelease.get('RF')!;
    const expectedHeading = Math.atan2(72.0 - 137.4, -195.0 - (-308.6));
    const postRot = resolveFielderRotationTarget(rfPostRelease);
    assert.ok(Math.abs(postRot.targetHeading - expectedHeading) < 1e-4);
    assert.equal(postRot.tauSec, 0.08);

    // Pre-catch CATCHING, no-throw CATCHING, and CAMPED_WAITING still face plate (0.0)
    const preCatchRot = resolveFielderRotationTarget({
      phase: 'CATCHING',
      headingAngle: expectedHeading,
    });
    assert.equal(preCatchRot.targetHeading, 0.0);
    assert.equal(preCatchRot.tauSec, 0.18);

    const campedRot = resolveFielderRotationTarget({
      phase: 'CAMPED_WAITING',
      headingAngle: expectedHeading,
    });
    assert.equal(campedRot.targetHeading, 0.0);
    assert.equal(campedRot.tauSec, 0.18);

    // No-throw fielded play keeps CATCHING phase and faces plate after hangTime
    const statesNoThrow = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: hangTime + 0.1,
      totalDuration: hangTime,
      isFielded: true,
    });
    const noThrowRot = resolveFielderRotationTarget(statesNoThrow.get('RF')!);
    assert.equal(noThrowRot.targetHeading, 0.0);
    assert.equal(noThrowRot.tauSec, 0.18);

    // Outer fielder <group key={fielder.id}> must not pass an inline position prop
    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../FielderLayer.tsx'), 'utf8');
    const groupStart = source.indexOf('key={fielder.id}');
    assert.ok(groupStart !== -1);
    const groupOpenTag = source.slice(groupStart, source.indexOf('>', groupStart));
    assert.equal(groupOpenTag.includes('position='), false);
  });
});

