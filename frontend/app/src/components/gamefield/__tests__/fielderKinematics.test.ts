import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  statcastToScene,
  computeFielderPursuit,
  computeAllFielderPositions,
  getCatchVisualProfile,
} from '../fielderKinematics';

describe('Fielder Pursuit Kinematics', () => {
  it('converts Statcast coordinates to Three.js scene coordinates', () => {
    // Statcast +X is right field, +Y is depth toward CF, +Z is height
    // Three.js X is +X, Y is +Z, Z is -Y
    const scenePos = statcastToScene(-115.0, 255.0, 0.0);
    assert.deepEqual(scenePos, [-115.0, 0.0, -255.0]);

    const elevated = statcastToScene(0.0, 320.0, 6.5);
    assert.deepEqual(elevated, [0.0, 6.5, -320.0]);
  });

  it('holds pre-pitch position during reaction delay beat', () => {
    // Fielder breaks after 0.25s reaction time
    const pursuit = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 3.0],
      elapsedTime: 0.15,
      totalDuration: 3.5,
      reactionDelay: 0.25,
    });

    assert.equal(pursuit.hasBroken, false);
    assert.deepEqual(pursuit.currentScenePos, [0.0, 0.0, -330.0]);
    assert.equal(pursuit.progress, 0.0);
  });

  it('smoothly interpolates scene position during sprint pursuit', () => {
    // Fielder sprints from (0, 330) to (20, 300) between t=0.25 and t=3.25
    const pursuit = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.75, // Halfway through sprint (1.5s into 3.0s sprint)
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });

    assert.equal(pursuit.hasBroken, true);
    assert.equal(pursuit.isArrived, false);
    assert.ok(Math.abs(pursuit.progress - 0.5) < 1e-3);
    // Position should be midpoint: X=10, Z=-315
    assert.ok(Math.abs(pursuit.currentScenePos[0] - 10.0) < 0.1);
    assert.ok(Math.abs(pursuit.currentScenePos[2] - (-315.0)) < 0.1);
    // Base mesh stays at turf level (Y = 0)
    assert.equal(pursuit.currentScenePos[1], 0.0);
  });

  it('locks exactly at target intercept coordinate upon arrival', () => {
    const pursuit = computeFielderPursuit({
      startStatcast: [-45.0, 115.0],
      targetStatcast: [-55.0, 105.0, 0.0],
      elapsedTime: 2.5,
      totalDuration: 2.0,
      reactionDelay: 0.25,
    });

    assert.equal(pursuit.isArrived, true);
    assert.equal(pursuit.progress, 1.0);
    assert.deepEqual(pursuit.currentScenePos, [-55.0, 0.0, -105.0]);
  });

  it('safely handles short hang times without division by zero', () => {
    // Rocket line drive arrives in 0.20s (< 0.25s default reaction)
    const pursuit = computeFielderPursuit({
      startStatcast: [-63.6, 63.6],
      targetStatcast: [-65.0, 64.0, 2.5],
      elapsedTime: 0.20,
      totalDuration: 0.20,
      reactionDelay: 0.25,
    });

    assert.equal(pursuit.isArrived, true);
    assert.equal(pursuit.progress, 1.0);
    assert.deepEqual(pursuit.currentScenePos, [-65.0, 0.0, -64.0]);
    assert.deepEqual(pursuit.gloveScenePos, [-65.0, 2.5, -64.0]);
  });

  it('computes heading angle facing sprint direction with standstill guard', () => {
    // Sprints toward positive X and toward home plate (positive scene Z)
    const moving = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.0,
      totalDuration: 3.0,
    });
    // deltaX = 20, deltaZ = -(300 - 330) = +30 -> atan2(20, 30) ≈ 0.588 rad
    assert.ok(Math.abs(moving.headingAngle - Math.atan2(20, 30)) < 1e-4);

    // Standstill at start position holds heading 0 without NaN
    const stationary = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [0.0, 330.0, 0.0],
      elapsedTime: 1.0,
      totalDuration: 3.0,
    });
    assert.equal(stationary.headingAngle, 0.0);
    assert.equal(Number.isNaN(stationary.headingAngle), false);
  });

  it('maps fielding types to distinct catch visual profiles', () => {
    const wallLeap = getCatchVisualProfile('WALL_LEAP');
    assert.equal(wallLeap.badgeLabel, 'WALL LEAP');
    assert.equal(wallLeap.ringColor, '#EF4444');
    assert.equal(wallLeap.isCaught, true);

    const sliding = getCatchVisualProfile('SLIDING_CATCH');
    assert.equal(sliding.badgeLabel, 'SLIDING CATCH');
    assert.equal(sliding.ringColor, '#F59E0B');
    assert.equal(sliding.isCaught, true);

    const scoop = getCatchVisualProfile('GROUND_SCOOP');
    assert.equal(scoop.badgeLabel, 'FIELDED');
    assert.equal(scoop.ringColor, '#3B82F6');
    assert.equal(scoop.isCaught, true);

    const routine = getCatchVisualProfile('ROUTINE_FLY_CATCH');
    assert.equal(routine.ringColor, '#10B981');
    assert.equal(routine.isCaught, true);

    const unfielded = getCatchVisualProfile('UNFIELDED');
    assert.equal(unfielded.isCaught, false);
    assert.equal(unfielded.showRing, false);

    const homerun = getCatchVisualProfile('HOME_RUN');
    assert.equal(homerun.isCaught, false);

    const foul = getCatchVisualProfile('FOUL');
    assert.equal(foul.isCaught, false);
  });

  it('updates all 8 fielders with off-ball shading when one fielder pursues', () => {
    const allFielders = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [-40.0, 290.0, 2.0],
      elapsedTime: 2.0,
      totalDuration: 3.0,
    });

    assert.equal(allFielders.size, 8);
    // CF is actively moving
    const cf = allFielders.get('CF');
    assert.ok(cf);
    assert.notDeepEqual(cf.scenePos, [0.0, 0.0, -335.0]);

    // LF shades slightly toward the ball to back up
    const lf = allFielders.get('LF');
    assert.ok(lf);
    assert.ok(lf.scenePos[0] > -122.0); // LF stepped toward center
  });

  it('sprints active chaser at physical speed on unfielded/HR balls without snapping to arrival', () => {
    // CF baseline is (0, 335). Target (0, 410, 0) is 75 ft away.
    // At t=2.0 with reactionDelay=0.25 and speed=28 fps: dist = 28 * 1.75 = 49 ft -> y = 384.
    const midChase = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 2.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    });

    const cfMid = midChase.get('CF');
    assert.ok(cfMid);
    assert.equal(cfMid.isPursuing, true);
    assert.equal(cfMid.isArrived, false);
    assert.ok(Math.abs(cfMid.scenePos[0] - 0.0) < 1e-4);
    assert.ok(Math.abs(cfMid.scenePos[2] - (-384.0)) < 1e-4);

    // At t=totalDuration=3.0 toward deep target [0, 430, 0], CF covers 28 * 2.75 = 77 ft -> y = 412 (not snapped to 430)
    const deepEndChase = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 430.0, 0.0],
      elapsedTime: 3.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    });

    const cfDeep = deepEndChase.get('CF');
    assert.ok(cfDeep);
    assert.equal(cfDeep.isPursuing, true);
    assert.equal(cfDeep.isArrived, false);
    assert.ok(Math.abs(cfDeep.scenePos[2] - (-412.0)) < 1e-4);

    // Even when physical chase reaches [0, 410] by t=3.0, isArrived remains false on unfielded balls
    const reachedEnd = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 3.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    });

    const cfReached = reachedEnd.get('CF');
    assert.ok(cfReached);
    assert.equal(cfReached.isPursuing, true);
    assert.equal(cfReached.isArrived, false);
    assert.deepEqual(cfReached.scenePos, [0.0, 0.0, -410.0]);
  });

  it('locks caught pursuit at interceptPoint with isArrived true when isFielded is true', () => {
    const caught = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [10.0, 310.0, 3.5],
      elapsedTime: 3.0,
      totalDuration: 3.0,
      isFielded: true,
      chaseSpeedFps: 28,
    });

    const cf = caught.get('CF');
    assert.ok(cf);
    assert.equal(cf.isPursuing, true);
    assert.equal(cf.isArrived, true);
    assert.deepEqual(cf.scenePos, [10.0, 0.0, -310.0]);
    assert.deepEqual(cf.glovePos, [10.0, 3.5, -310.0]);
  });

  it('moves non-chasing outfielders to backup offset on deep outfield balls while keeping infield shade capped', () => {
    const deepPlay = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 2.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    });

    // Backup point is 25 ft behind [0, 410] along radial -> [0, 435].
    // LF starts at [-122, 268]. Vector to [0, 435] is (122, 167), length ~206.82.
    // At t=2.0 (dt=1.75s) and 60% of 28 fps = 16.8 fps, LF travels 29.4 ft (> 3.5 ft shade cap).
    const lf = deepPlay.get('LF');
    assert.ok(lf);
    const lfMoved = Math.hypot(lf.scenePos[0] - (-122.0), (-lf.scenePos[2]) - 268.0);
    assert.ok(Math.abs(lfMoved - 29.4) < 0.1, `Expected LF backup ~29.4 ft, got ${lfMoved}`);

    // At long elapsed time, backup travel is capped at 40 ft
    const deepLate = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 10.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    });
    const lfLate = deepLate.get('LF');
    assert.ok(lfLate);
    const lfLateMoved = Math.hypot(lfLate.scenePos[0] - (-122.0), (-lfLate.scenePos[2]) - 268.0);
    assert.ok(Math.abs(lfLateMoved - 40.0) < 0.1, `Expected LF backup capped at 40 ft, got ${lfLateMoved}`);

    // Infielders retain 2.0 ft anticipation shade cap
    const ss = deepPlay.get('SS');
    assert.ok(ss);
    const ssMoved = Math.hypot(ss.scenePos[0] - (-45.0), (-ss.scenePos[2]) - 115.0);
    assert.ok(ssMoved <= 2.0 + 1e-4, `Expected SS shade <= 2.0 ft, got ${ssMoved}`);

    // On shallow balls (targetY <= 175), non-chasing outfielders keep 3.5 ft shade cap
    const shallowPlay = computeAllFielderPositions({
      activeFielderId: 'SS',
      activeStartStatcast: [-45.0, 115.0],
      activeTargetStatcast: [0.0, 140.0, 0.0],
      elapsedTime: 2.0,
      totalDuration: 2.0,
      isFielded: true,
      chaseSpeedFps: 28,
    });
    const lfShallow = shallowPlay.get('LF');
    assert.ok(lfShallow);
    const lfShallowMoved = Math.hypot(lfShallow.scenePos[0] - (-122.0), (-lfShallow.scenePos[2]) - 268.0);
    assert.ok(lfShallowMoved <= 3.5 + 1e-4, `Expected LF shallow shade <= 3.5 ft, got ${lfShallowMoved}`);
  });
});

