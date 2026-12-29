import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  statcastToScene,
  computeFielderPursuit,
  computeAllFielderPositions,
  computeDirectionalPenalty,
  evaluateFielderSegment,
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

  it('smoothly accelerates and decelerates scene position during physical sprint pursuit', () => {
    // Fielder sprints ~36 ft from (0, 330) to (20, 300) physically, arriving before t=3.25s
    const atOneSec = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.0,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });

    assert.equal(atOneSec.hasBroken, true);
    assert.equal(atOneSec.isArrived, false);
    assert.equal(atOneSec.phase, 'PURSUING');
    assert.ok(atOneSec.progress > 0.0 && atOneSec.progress < 1.0);
    // Position lies along straight line from (0, -330) to (20, -300) and turf mesh stays at Y = 0
    assert.ok(atOneSec.currentScenePos[0] > 0.0 && atOneSec.currentScenePos[0] < 20.0);
    assert.ok(atOneSec.currentScenePos[2] > -330.0 && atOneSec.currentScenePos[2] < -300.0);
    assert.equal(atOneSec.currentScenePos[1], 0.0);

    // Monotonic progress through arrival and camped wait
    const atMid = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.5,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    const atEnd = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 3.25,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    assert.ok(atMid.progress > atOneSec.progress);
    assert.equal(atEnd.isArrived, true);
    assert.equal(atEnd.progress, 1.0);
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

    assert.equal(allFielders.size, 9);
    // CF is actively moving
    const cf = allFielders.get('CF');
    assert.ok(cf);
    assert.notDeepEqual(cf.scenePos, [0.0, 0.0, -335.0]);

    // LF shades slightly toward the ball to back up
    const lf = allFielders.get('LF');
    assert.ok(lf);
    assert.ok(lf.scenePos[0] > -122.0); // LF stepped toward center
  });

  it('sprints active chaser with KinematicSegment acceleration on unfielded/HR balls without snapping to arrival', () => {
    // CF baseline is (0, 335). Target (0, 410, 0) is 75 ft away.
    // With reactionDelay=0.25, vCap=28, tau=0.60, brakeDecel=65:
    // At t=0.35 (tMove=0.10), distance should ramp smoothly (< 0.5 ft), not jump linearly to 2.8 ft.
    const justBroken = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 0.35,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28,
    }).get('CF')!;
    const earlyMoved = -justBroken.scenePos[2] - 335.0;
    assert.ok(
      earlyMoved > 0.0 && earlyMoved < 0.5,
      `Expected smooth tau=0.60 ramp right after reaction (0 < d < 0.5 ft), got ${earlyMoved.toFixed(3)}`,
    );

    const expectedMid = evaluateFielderSegment(
      {
        startPos: [0.0, 0.0, -335.0],
        targetPos: [0.0, 0.0, -410.0],
        startTime: 0.0,
        reactionDelay: 0.25,
        maxSprintFps: 28.0,
        effortFactor: 1.0,
        tauAccel: 0.60,
        brakeDecelFps2: 65.0,
      },
      2.0,
    );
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
    assert.ok(Math.abs(cfMid.scenePos[0] - expectedMid.position[0]) < 1e-4);
    assert.ok(Math.abs(cfMid.scenePos[2] - expectedMid.position[2]) < 1e-4);

    // At t=totalDuration=3.0 toward deep target [0, 430, 0], CF stays on biomechanical curve (not snapped to 430)
    const expectedDeep = evaluateFielderSegment(
      {
        startPos: [0.0, 0.0, -335.0],
        targetPos: [0.0, 0.0, -430.0],
        startTime: 0.0,
        reactionDelay: 0.25,
        maxSprintFps: 28.0,
        effortFactor: 1.0,
        tauAccel: 0.60,
        brakeDecelFps2: 65.0,
      },
      3.0,
    );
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
    assert.ok(Math.abs(cfDeep.scenePos[2] - expectedDeep.position[2]) < 1e-4);
    assert.ok(-cfDeep.scenePos[2] < 430.0);

    // Even when physical chase reaches [0, 410] by t=4.5, isArrived remains false on unfielded balls
    const reachedEnd = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 4.5,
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

    // Backup point is 25 ft behind [0, 410] along radial -> [0, 435], capped at maxTravel=40 ft.
    // At t=2.0 (dt=1.75s) with smoothstep easing over 40 / 16.8 = 2.381s (u=0.735), LF eases smoothly toward backup (> 3.5 ft shade cap, < 40 ft cap).
    const lf = deepPlay.get('LF');
    assert.ok(lf);
    const lfMoved = Math.hypot(lf.scenePos[0] - (-122.0), (-lf.scenePos[2]) - 268.0);
    assert.ok(lfMoved > 15.0 && lfMoved < 40.0, `Expected smooth LF backup between 15 and 40 ft, got ${lfMoved}`);

    // On caught fly balls (isFielded: true), backup outfielders jog/shade gently (<= 14 ft) rather than full 40 ft sprint
    const caughtDeepPlay = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [130.0, 280.0, 4.5],
      elapsedTime: 4.0,
      totalDuration: 4.0,
      isFielded: true,
      chaseSpeedFps: 28,
    });
    const cfOnRfFly = caughtDeepPlay.get('CF');
    assert.ok(cfOnRfFly);
    const cfMoved = Math.hypot(cfOnRfFly.scenePos[0] - 0.0, (-cfOnRfFly.scenePos[2]) - 335.0);
    assert.ok(cfMoved <= 14.01, `Expected gentle CF shade <= 14 ft on caught RF fly, got ${cfMoved}`);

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

  it('triggers SS and 2B to break and chase grounders up the middle even when CF fields it', () => {
    const upTheMiddle = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 260.0, 0.0],
      elapsedTime: 1.5,
      totalDuration: 2.2,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    });

    const ss = upTheMiddle.get('SS');
    const secondBase = upTheMiddle.get('2B');
    assert.ok(ss && secondBase);
    const ssMoved = Math.hypot(ss.scenePos[0] - (-45.0), (-ss.scenePos[2]) - 115.0);
    const b2Moved = Math.hypot(secondBase.scenePos[0] - 45.0, (-secondBase.scenePos[2]) - 115.0);
    assert.ok(ssMoved > 8.0, `Expected SS to chase >8 ft, got ${ssMoved}`);
    assert.ok(b2Moved > 8.0, `Expected 2B to chase >8 ft, got ${b2Moved}`);
  });

  it('sends 1B to cover first base bag on grounders fielded by 3B, SS, or 2B', () => {
    for (const fielderId of ['3B', 'SS', '2B'] as const) {
      const play = computeAllFielderPositions({
        activeFielderId: fielderId,
        activeStartStatcast: fielderId === '2B' ? [45.0, 115.0] : [-45.0, 115.0],
        activeTargetStatcast: fielderId === '2B' ? [35.0, 115.0, 0.0] : [-40.0, 115.0, 0.0],
        elapsedTime: 2.1,
        totalDuration: 1.5,
        isFielded: true,
        isGrounder: true,
        chaseSpeedFps: 28,
      });
      const firstBase = play.get('1B');
      assert.ok(firstBase);
      assert.ok(Math.abs(firstBase.scenePos[0] - 63.64) < 0.2, `1B X for ${fielderId}: ${firstBase.scenePos[0]}`);
      assert.ok(Math.abs(firstBase.scenePos[2] - (-63.64)) < 0.2, `1B Z for ${fielderId}: ${firstBase.scenePos[2]}`);
    }
  });

  it('sends P to cover 1B on 1B grounders and SS/2B to cover 2B on opposite-side grounders', () => {
    const rightSide = computeAllFielderPositions({
      activeFielderId: '1B',
      activeStartStatcast: [63.3, 81.0],
      activeTargetStatcast: [70.0, 85.0, 0.0],
      elapsedTime: 4.0,
      totalDuration: 1.5,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    });
    const pitcher = rightSide.get('P');
    const ssCover = rightSide.get('SS');
    assert.ok(pitcher && ssCover);
    assert.ok(Math.abs(pitcher.scenePos[0] - 63.64) < 0.5, `Expected P at 1B X, got ${pitcher.scenePos[0]}`);
    assert.ok(Math.abs(pitcher.scenePos[2] - (-63.64)) < 0.5, `Expected P at 1B Z, got ${pitcher.scenePos[2]}`);
    assert.ok(Math.abs(ssCover.scenePos[0] - 0.0) < 0.5, `Expected SS at 2B X, got ${ssCover.scenePos[0]}`);
    assert.ok(Math.abs(ssCover.scenePos[2] - (-127.28)) < 0.5, `Expected SS at 2B Z, got ${ssCover.scenePos[2]}`);

    const leftSide = computeAllFielderPositions({
      activeFielderId: '3B',
      activeStartStatcast: [-60.5, 78.1],
      activeTargetStatcast: [-68.0, 82.0, 0.0],
      elapsedTime: 3.5,
      totalDuration: 1.5,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    });
    const b2Cover = leftSide.get('2B');
    assert.ok(b2Cover);
    assert.ok(Math.abs(b2Cover.scenePos[0] - 0.0) < 0.5, `Expected 2B at 2B X, got ${b2Cover.scenePos[0]}`);
    assert.ok(Math.abs(b2Cover.scenePos[2] - (-127.28)) < 0.5, `Expected 2B at 2B Z, got ${b2Cover.scenePos[2]}`);
  });

  it('shows effort by chasing balls that travel through a fielder zone even behind them', () => {
    // Ball hit to (-55, 210) travels through SS's zone (-65..0, 65..155.5) and goes behind SS
    const throughSsZone = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-55.0, 210.0, 0.0],
      elapsedTime: 2.0,
      totalDuration: 2.2,
      isFielded: true,
      isGrounder: false,
      chaseSpeedFps: 28,
    });
    const ss = throughSsZone.get('SS');
    assert.ok(ss);
    const ssY = -ss.scenePos[2];
    assert.ok(ssY > 125.0, `Expected SS to chase back into zone behind y=115, got y=${ssY}`);
  });

  it('continues chasing while ball(t) is in SS zone and stops only after ball(t) exits SS zone', () => {
    // Slow grounder to deep left-center (-40, 280): stays in SS zone (y<=163.5) until t ~ 2.04s
    const samples: [number, number, number, number][] = [
      [0.0, 0.0, 2.0, 0.0],
      [-10.0, 70.0, 0.0, 0.8],
      [-23.3, 163.5, 0.0, 2.04],
      [-40.0, 280.0, 0.0, 3.6],
    ];
    const at12 = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-40.0, 280.0, 0.0],
      samples,
      elapsedTime: 1.2,
      totalDuration: 3.6,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    }).get('SS');
    const at19 = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-40.0, 280.0, 0.0],
      samples,
      elapsedTime: 1.9,
      totalDuration: 3.6,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    }).get('SS');
    const at25 = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-40.0, 280.0, 0.0],
      samples,
      elapsedTime: 2.5,
      totalDuration: 3.6,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    }).get('SS');
    const at34 = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-40.0, 280.0, 0.0],
      samples,
      elapsedTime: 3.4,
      totalDuration: 3.6,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28,
    }).get('SS');

    assert.ok(at12 && at19 && at25 && at34);
    const moved12 = Math.hypot(at12.scenePos[0] - (-45.0), (-at12.scenePos[2]) - 115.0);
    const moved19 = Math.hypot(at19.scenePos[0] - (-45.0), (-at19.scenePos[2]) - 115.0);
    const moved25 = Math.hypot(at25.scenePos[0] - (-45.0), (-at25.scenePos[2]) - 115.0);
    // Still actively moving between t=1.2s and t=1.9s while ball is in SS zone (past old 20ft cap)
    assert.ok(moved19 > moved12 + 5.0, `Expected SS to keep chasing between 1.2s and 1.9s: ${moved12} -> ${moved19}`);
    assert.ok(moved25 > 25.0, `Expected SS to chase >25 ft before zone exit, got ${moved25}`);
    // Completely stopped once ball has exited SS zone (t=2.5s vs t=3.4s)
    assert.ok(Math.abs(at34.scenePos[0] - at25.scenePos[0]) < 1e-6);
    assert.ok(Math.abs(at34.scenePos[2] - at25.scenePos[2]) < 1e-6);
  });

  it('evaluates closed-form biomechanical acceleration and braking via evaluateFielderSegment', () => {
    const seg = {
      startPos: [45.0, 0.0, -115.0] as [number, number, number],
      targetPos: [0.0, 0.0, -127.28] as [number, number, number],
      startTime: 0.0,
      reactionDelay: 0.22,
      maxSprintFps: 28.0,
      effortFactor: 1.0,
      tauAccel: 0.60,
      brakeDecelFps2: 20.0,
    };
    const atReact = evaluateFielderSegment(seg, 0.20);
    assert.equal(atReact.speedFps, 0);
    assert.deepEqual(atReact.position, seg.startPos);

    const at10 = evaluateFielderSegment(seg, 1.0);
    const d10 = Math.hypot(at10.position[0] - seg.startPos[0], at10.position[2] - seg.startPos[2]);
    assert.ok(Math.abs(d10 - 9.6) < 0.2, `Expected ~9.6 ft at t=1.0s, got ${d10}`);

    const at20 = evaluateFielderSegment(seg, 2.0);
    const d20 = Math.hypot(at20.position[0] - seg.startPos[0], at20.position[2] - seg.startPos[2]);
    assert.ok(d20 > 28.0 && d20 <= 34.5, `Expected ~33.9 ft (or braking) at t=2.0s, got ${d20}`);

    const at32 = evaluateFielderSegment(seg, 3.2);
    assert.equal(at32.arrived, true);
    assert.equal(at32.speedFps, 0);
    assert.ok(Math.hypot(at32.position[0] - seg.targetPos[0], at32.position[2] - seg.targetPos[2]) < 1e-4);
  });

  it('keeps 2B in mid-sprint at SS intercept (t=1.15s) and pivots 3B at depth plane (y=84 ft)', () => {
    const samples: [number, number, number, number][] = [
      [0.0, 0.0, 2.0, 0.0],
      [-22.0, 60.0, 0.0, 0.50],
      [-31.0, 84.0, 0.0, 0.70],
      [-42.0, 116.0, 0.0, 1.15],
    ];
    const atIntercept = computeAllFielderPositions({
      activeFielderId: 'SS',
      activeStartStatcast: [-45.0, 115.0],
      activeTargetStatcast: [-42.0, 116.0, 0.0],
      samples,
      elapsedTime: 1.15,
      totalDuration: 1.15,
      reactionDelay: 0.22,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28.0,
    });
    const b2Mid = atIntercept.get('2B');
    const b3Mid = atIntercept.get('3B');
    assert.ok(b2Mid && b3Mid);
    const b2Moved = Math.hypot(b2Mid.scenePos[0] - 45.0, (-b2Mid.scenePos[2]) - 115.0);
    assert.ok(b2Moved > 5.0 && b2Moved < 18.0, `Expected 2B in mid-sprint at t=1.15s, got ${b2Moved}`);
    assert.equal(b2Mid.isArrived, false);

    // By t=3.5s, 2B has arrived at 2B bag and 3B has pivoted to cover 3B bag (-63.64, 63.64)
    const atCover = computeAllFielderPositions({
      activeFielderId: 'SS',
      activeStartStatcast: [-45.0, 115.0],
      activeTargetStatcast: [-42.0, 116.0, 0.0],
      samples,
      elapsedTime: 3.5,
      totalDuration: 1.15,
      reactionDelay: 0.22,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28.0,
    });
    const b2Done = atCover.get('2B');
    const b3Done = atCover.get('3B');
    assert.ok(b2Done && b3Done);
    assert.ok(Math.hypot(b2Done.scenePos[0] - 0.0, b2Done.scenePos[2] - (-127.28)) < 0.2);
    assert.ok(Math.hypot(b3Done.scenePos[0] - (-63.64), b3Done.scenePos[2] - (-63.64)) < 1.0);
  });

  it('keeps 1B inside its responsibility zone boundary on pop flies in 2B zone', () => {
    // Pop fly to (45, 128) is strictly inside 2B's zone (y <= 155.5) and outside 1B's zone (y <= 120)
    const samples: [number, number, number, number][] = [
      [0.0, 0.0, 2.0, 0.0],
      [22.5, 64.0, 45.0, 1.8],
      [45.0, 128.0, 0.0, 3.6],
    ];
    const atPop = computeAllFielderPositions({
      activeFielderId: '2B',
      activeStartStatcast: [45.0, 115.0],
      activeTargetStatcast: [45.0, 128.0, 0.0],
      samples,
      elapsedTime: 3.6,
      totalDuration: 3.6,
      reactionDelay: 0.22,
      isFielded: true,
      isGrounder: false,
      chaseSpeedFps: 26.0,
    });
    const b1 = atPop.get('1B');
    assert.ok(b1);
    const b1X = b1.scenePos[0];
    const b1Y = -b1.scenePos[2];
    assert.ok(
      b1Y <= 85.0 && b1X >= 60.0,
      `Expected 1B to hold/shade near (63.3, 81.0) instead of chasing into 2B zone, got (${b1X.toFixed(1)}, ${b1Y.toFixed(1)})`,
    );
  });

  it('applies Statcast directional cone penalties for coming in, lateral, and going back', () => {
    // CF at [0, 0, -335]
    const comingIn = computeDirectionalPenalty([0, 0, -335], [0, 0, -280]);
    assert.equal(comingIn.speedMult, 1.0);
    assert.equal(comingIn.turnDelaySec, 0.0);
    assert.ok(comingIn.angleDeg < 1.0);

    const lateral = computeDirectionalPenalty([0, 0, -335], [60, 0, -335]);
    assert.equal(lateral.speedMult, 0.97);
    assert.equal(lateral.turnDelaySec, 0.03);
    assert.ok(Math.abs(lateral.angleDeg - 90.0) < 1.0);

    const goingBack = computeDirectionalPenalty([0, 0, -335], [0, 0, -405]);
    assert.equal(goingBack.speedMult, 0.86);
    assert.equal(goingBack.turnDelaySec, 0.08);
    assert.ok(goingBack.angleDeg >= 179.0);
  });

  it('arrives early and enters CAMPED_WAITING on a routine 12 ft SS pop-up', () => {
    const midWait = computeFielderPursuit({
      startStatcast: [-45.0, 115.0],
      targetStatcast: [-45.0, 127.0, 4.0],
      elapsedTime: 2.5,
      totalDuration: 4.6,
    });
    assert.equal(midWait.isArrived, true);
    assert.equal(midWait.phase, 'CAMPED_WAITING');
    assert.ok(Math.abs(midWait.effortFactor - 0.78) < 0.02, `Expected ~0.78 effort, got ${midWait.effortFactor}`);
    assert.ok(midWait.campedWaitSec >= 2.8, `Expected >=2.8s camped wait, got ${midWait.campedWaitSec}`);
    assert.deepEqual(midWait.currentScenePos, [-45.0, 0.0, -127.0]);
  });

  it('applies going-back penalty on deep 72 ft CF fly so CF settles shortly before catch', () => {
    const atThreeSec = computeFielderPursuit({
      startStatcast: [0.0, 335.0],
      targetStatcast: [0.0, 407.0, 4.0],
      elapsedTime: 3.0,
      totalDuration: 4.6,
    });
    assert.equal(atThreeSec.phase, 'PURSUING');
    assert.equal(atThreeSec.isArrived, false);
    assert.ok(atThreeSec.directionAngleDeg >= 150);
    assert.ok(
      atThreeSec.campedWaitSec > 0.15 && atThreeSec.campedWaitSec < 1.1,
      `Expected ~0.5-0.8s settle time, got ${atThreeSec.campedWaitSec}`,
    );
  });

  it('runs at 1.00 effort with near-zero wait on a tight 96 ft alley gapper', () => {
    const gapper = computeFielderPursuit({
      startStatcast: [0.0, 335.0],
      targetStatcast: [-92.0, 308.0, 3.5],
      elapsedTime: 3.5,
      totalDuration: 3.85,
      telemetry: { catchType: 'RUNNING_CATCH' },
    });
    assert.equal(gapper.effortFactor, 1.0);
    assert.ok(gapper.campedWaitSec <= 0.15, `Expected <=0.15s wait, got ${gapper.campedWaitSec}`);
  });

  it('never teleports or snaps at t = totalDuration on tight plays or fast grounders', () => {
    const cases = [
      {
        name: 'tight 96 ft alley gapper',
        startStatcast: [0.0, 335.0] as [number, number],
        targetStatcast: [-92.0, 308.0, 3.5] as [number, number, number],
        totalDuration: 3.85,
        isGroundBall: false,
        catchType: 'RUNNING_CATCH',
      },
      {
        name: 'fast 25 ft SS grounder in 0.90s',
        startStatcast: [-45.0, 115.0] as [number, number],
        targetStatcast: [-20.0, 115.0, 0.0] as [number, number, number],
        totalDuration: 0.90,
        isGroundBall: true,
        catchType: 'GROUND_SCOOP',
      },
    ];

    for (const c of cases) {
      const dt = 0.02;
      const prev = computeFielderPursuit({
        startStatcast: c.startStatcast,
        targetStatcast: c.targetStatcast,
        elapsedTime: c.totalDuration - 2 * dt,
        totalDuration: c.totalDuration,
        isGroundBall: c.isGroundBall,
        telemetry: { catchType: c.catchType },
      });
      const before = computeFielderPursuit({
        startStatcast: c.startStatcast,
        targetStatcast: c.targetStatcast,
        elapsedTime: c.totalDuration - dt,
        totalDuration: c.totalDuration,
        isGroundBall: c.isGroundBall,
        telemetry: { catchType: c.catchType },
      });
      const atCatch = computeFielderPursuit({
        startStatcast: c.startStatcast,
        targetStatcast: c.targetStatcast,
        elapsedTime: c.totalDuration,
        totalDuration: c.totalDuration,
        isGroundBall: c.isGroundBall,
        telemetry: { catchType: c.catchType },
      });
      const prevStepFt = Math.hypot(
        before.currentScenePos[0] - prev.currentScenePos[0],
        before.currentScenePos[2] - prev.currentScenePos[2],
      );
      const lastStepFt = Math.hypot(
        atCatch.currentScenePos[0] - before.currentScenePos[0],
        atCatch.currentScenePos[2] - before.currentScenePos[2],
      );
      assert.ok(
        Math.abs(lastStepFt - prevStepFt) <= 0.35,
        `${c.name}: discontinuous step (prev=${prevStepFt.toFixed(2)} ft, last=${lastStepFt.toFixed(2)} ft)`,
      );
    }
  });

  it('uses per-fielder Player sprint speeds for off-ball fielder movement', () => {
    const samples: [number, number, number, number][] = [
      [0.0, 0.0, 2.0, 0.0],
      [-22.0, 60.0, 0.0, 0.50],
      [-31.0, 84.0, 0.0, 0.70],
      [-42.0, 116.0, 0.0, 1.15],
    ];
    const baseParams = {
      activeFielderId: 'SS',
      activeStartStatcast: [-45.0, 115.0] as [number, number],
      activeTargetStatcast: [-42.0, 116.0, 0.0] as [number, number, number],
      samples,
      elapsedTime: 1.15,
      totalDuration: 1.15,
      reactionDelay: 0.22,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28.0,
    };
    const slowStates = computeAllFielderPositions({
      ...baseParams,
      fielderSprintSpeedsFps: { '2B': 18.0 },
    });
    const fastStates = computeAllFielderPositions({
      ...baseParams,
      fielderSprintSpeedsFps: { '2B': 30.0 },
    });
    const slow = slowStates.get('2B');
    const fast = fastStates.get('2B');
    assert.ok(slow && fast);
    const moved = (state: { scenePos: [number, number, number] }) =>
      Math.hypot(state.scenePos[0] - 45.0, state.scenePos[2] - -115.0);
    assert.ok(
      moved(fast) > moved(slow) + 2.0,
      `expected faster 2B sprint to travel farther (fast=${moved(fast).toFixed(2)}, slow=${moved(slow).toFixed(2)})`,
    );
  });

  it('moves cutoff infielder and base-covering infielders during ball flight on fly balls and line drives (not just grounders)', () => {
    const flyWithRoles = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [110.0, 290.0, 0.0],
      elapsedTime: 1.6,
      totalDuration: 2.8,
      isFielded: false,
      isGrounder: false,
      fieldingRoles: {
        pursuer: 'RF',
        cutoff: { fielder_id: '2B', target: [62.0, 165.0], intended_base: '3B' },
        covers: {
          '1B': { fielder_id: '1B', target: [63.64, 63.64] },
          '2B': { fielder_id: 'SS', target: [0.0, 127.28] },
          '3B': { fielder_id: '3B', target: [-63.64, 63.64] },
          HOME: { fielder_id: 'C', target: [0.0, 0.0] },
        },
      },
    });

    const cutoff2B = flyWithRoles.get('2B');
    const cover1B = flyWithRoles.get('1B');
    const coverSS = flyWithRoles.get('SS');
    const cover3B = flyWithRoles.get('3B');
    const coverC = flyWithRoles.get('C');
    const backupP = flyWithRoles.get('P');
    assert.ok(cutoff2B && cover1B && coverSS && cover3B && coverC && backupP);

    const distFrom = (s: { scenePos: [number, number, number] }, x: number, y: number) =>
      Math.hypot(s.scenePos[0] - x, -s.scenePos[2] - y);

    // Cutoff 2B broke immediately during ball flight toward [62, 165]
    assert.ok(
      distFrom(cutoff2B, 45.0, 115.0) > 15.0,
      `Expected cutoff 2B to break >15 ft toward [62, 165], got ${distFrom(cutoff2B, 45.0, 115.0).toFixed(2)}`,
    );
    // Base covers moved toward their assigned bags during ball flight
    assert.ok(
      distFrom(cover1B, 63.3, 81.0) > 10.0,
      `Expected 1B to break to 1B bag on fly ball, got ${distFrom(cover1B, 63.3, 81.0).toFixed(2)}`,
    );
    assert.ok(
      distFrom(coverSS, -45.0, 115.0) > 15.0,
      `Expected SS to break to 2B bag on fly ball, got ${distFrom(coverSS, -45.0, 115.0).toFixed(2)}`,
    );
    assert.ok(
      distFrom(cover3B, -60.5, 78.1) > 8.0,
      `Expected 3B to break to 3B bag on fly ball, got ${distFrom(cover3B, -60.5, 78.1).toFixed(2)}`,
    );
    assert.ok(
      distFrom(coverC, 0.0, -2.5) > 1.0,
      `Expected C to cover HOME on fly ball, got ${distFrom(coverC, 0.0, -2.5).toFixed(2)}`,
    );
    assert.ok(
      distFrom(backupP, 0.0, 60.5) > 12.0,
      `Expected P to back up behind 3B on RF fly ball, got ${distFrom(backupP, 0.0, 60.5).toFixed(2)}`,
    );

    // Line drive without fieldingRoles still rotates base-covering infielders during ball flight
    const lineDriveNoRoles = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-130.0, 285.0, 0.0],
      elapsedTime: 1.6,
      totalDuration: 2.8,
      isFielded: false,
      isGrounder: false,
    });
    const ld1B = lineDriveNoRoles.get('1B');
    const ld2B = lineDriveNoRoles.get('2B');
    const ld3B = lineDriveNoRoles.get('3B');
    const ldC = lineDriveNoRoles.get('C');
    assert.ok(ld1B && ld2B && ld3B && ldC);
    assert.ok(distFrom(ld1B, 63.3, 81.0) > 10.0, 'Expected 1B to rotate on line drive without fieldingRoles');
    assert.ok(distFrom(ld2B, 45.0, 115.0) > 15.0, 'Expected 2B to cover 2B bag on LF line drive without fieldingRoles');
    assert.ok(distFrom(ld3B, -60.5, 78.1) > 8.0, 'Expected 3B to cover 3B bag on LF line drive without fieldingRoles');
    assert.ok(distFrom(ldC, 0.0, -2.5) > 1.0, 'Expected C to cover HOME on LF line drive without fieldingRoles');

    // 1B-side grounder (x > 15, y < 110) sends P to cover 1B bag
    const firstBaseSideGrounder = computeAllFielderPositions({
      activeFielderId: '2B',
      activeStartStatcast: [45.0, 100.0],
      activeTargetStatcast: [55.0, 85.0, 0.0],
      elapsedTime: 4.0,
      totalDuration: 1.4,
      isFielded: true,
      isGrounder: true,
    });
    const pCovering = firstBaseSideGrounder.get('P');
    assert.ok(pCovering);
    assert.ok(
      distFrom(pCovering, 63.64, 63.64) < 0.5,
      `Expected P at 1B bag on 1B-side grounder (x>15, y<110), got (${pCovering.scenePos[0].toFixed(2)}, ${(-pCovering.scenePos[2]).toFixed(2)})`,
    );
  });

  it('uses individual backend sprint_speed_fps and reaction_delay_s so fast fielder arrives earlier than slow fielder', () => {
    const baseProfile = (id: string, x: number, y: number, fast: boolean) => ({
      position_id: id,
      player_id: fast ? 1 : 2,
      player_name: fast ? 'Fast' : 'Slow',
      x,
      y,
      depth_ft: Math.hypot(x, y),
      sprint_speed_fps: fast ? 30.5 : 23.0,
      reaction_delay_s: fast ? 0.18 : 0.45,
      route_efficiency: fast ? 0.98 : 0.85,
    });

    const roles = {
      pursuer: 'CF',
      cutoff: { fielder_id: 'SS', target: [-35.0, 170.0] as [number, number], intended_base: '3B' },
      covers: {
        '1B': { fielder_id: '1B', target: [63.64, 63.64] as [number, number] },
        '2B': { fielder_id: '2B', target: [0.0, 127.28] as [number, number] },
        '3B': { fielder_id: '3B', target: [-63.64, 63.64] as [number, number] },
        HOME: { fielder_id: 'C', target: [0.0, 0.0] as [number, number] },
      },
    };

    const fastAt27 = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [-65.0, 295.0, 0.0],
      elapsedTime: 2.7,
      totalDuration: 3.0,
      isFielded: false,
      fieldingRoles: roles,
      fielderProfiles: {
        CF: baseProfile('CF', 0.0, 335.0, true),
        SS: baseProfile('SS', -45.0, 115.0, true),
        '1B': baseProfile('1B', 68.0, 92.0, true),
        '2B': baseProfile('2B', 45.0, 115.0, true),
        '3B': baseProfile('3B', -60.5, 78.1, true),
        C: { ...baseProfile('C', 0.0, 0.0, true), reaction_delay_s: 0.0 },
      },
    });

    const slowAt27 = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [-65.0, 295.0, 0.0],
      elapsedTime: 2.7,
      totalDuration: 3.0,
      isFielded: false,
      fieldingRoles: roles,
      fielderProfiles: {
        CF: baseProfile('CF', 0.0, 335.0, false),
        SS: baseProfile('SS', -45.0, 115.0, false),
        '1B': baseProfile('1B', 68.0, 92.0, false),
        '2B': baseProfile('2B', 45.0, 115.0, false),
        '3B': baseProfile('3B', -60.5, 78.1, false),
        C: baseProfile('C', 0.0, 0.0, false),
      },
    });

    const fastSS = fastAt27.get('SS');
    const slowSS = slowAt27.get('SS');
    const fast1B = fastAt27.get('1B');
    const slow1B = slowAt27.get('1B');
    const fastCF = fastAt27.get('CF');
    const slowCF = slowAt27.get('CF');
    assert.ok(fastSS && slowSS && fast1B && slow1B && fastCF && slowCF);

    const distTo = (s: { scenePos: [number, number, number] }, x: number, y: number) =>
      Math.hypot(s.scenePos[0] - x, -s.scenePos[2] - y);

    // Fast cutoff SS and bag-covering 1B are significantly closer/arrived compared to slow
    assert.ok(
      distTo(fastSS, -35.0, 170.0) + 12.0 < distTo(slowSS, -35.0, 170.0),
      `Expected fast SS much closer to cutoff than slow SS (fast=${distTo(fastSS, -35, 170).toFixed(2)}, slow=${distTo(slowSS, -35, 170).toFixed(2)})`,
    );
    assert.equal(fast1B.isArrived, true);
    assert.ok(
      distTo(slow1B, 63.64, 63.64) > 0.5,
      `Expected slow 1B still en route at t=2.7s, got dist=${distTo(slow1B, 63.64, 63.64).toFixed(2)}`,
    );
    // Fast CF pursuer (without chaseSpeedFps override) arrives earlier than slow CF
    assert.ok(
      distTo(fastCF, -65.0, 295.0) + 10.0 < distTo(slowCF, -65.0, 295.0),
      `Expected fast CF much closer to ball than slow CF (fast=${distTo(fastCF, -65, 295).toFixed(2)}, slow=${distTo(slowCF, -65, 295).toFixed(2)})`,
    );

    // Verify explicit x=0.0, y=0.0 on profile C is preserved (not overwritten by fallback y=-2.5)
    const fastCAtZero = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [-45.0, 310.0, 0.0],
      elapsedTime: 0.0,
      totalDuration: 3.0,
      fielderProfiles: {
        C: { ...baseProfile('C', 0.0, 0.0, true), reaction_delay_s: 0.0 },
      },
    }).get('C');
    assert.ok(fastCAtZero);
    assert.deepEqual(fastCAtZero.scenePos, [0.0, 0.0, -0.0]);
  });

  it('keeps receiver movement continuous across throwStartTime without teleporting', () => {
    const throws = [
      {
        thrower_id: 'RF',
        receiver_id: '2B',
        target_base: '3B',
        target_point: [62.0, 165.0, 5.0] as [number, number, number],
        throw_start_time_s: 2.9,
        ball_arrival_time_s: 3.9,
        is_cutoff: true,
        out_attempt: false,
      },
      {
        thrower_id: '2B',
        receiver_id: '3B',
        target_base: '3B',
        target_point: [-63.64, 63.64, 3.0] as [number, number, number],
        throw_start_time_s: 4.2,
        ball_arrival_time_s: 5.1,
        is_cutoff: false,
        out_attempt: true,
      },
    ];
    const fieldingRoles = {
      pursuer: 'RF',
      cutoff: { fielder_id: '2B', target: [62.0, 165.0] as [number, number], intended_base: '3B' },
      covers: {
        '1B': { fielder_id: '1B', target: [63.64, 63.64] as [number, number] },
        '2B': { fielder_id: 'SS', target: [0.0, 127.28] as [number, number] },
        '3B': { fielder_id: '3B', target: [-63.64, 63.64] as [number, number] },
        HOME: { fielder_id: 'C', target: [0.0, 0.0] as [number, number] },
      },
    };
    const profiles = {
      RF: { position_id: 'RF', player_id: 9, player_name: 'RF', x: 122.0, y: 268.0, depth_ft: 294, sprint_speed_fps: 27.5, reaction_delay_s: 0.25, route_efficiency: 0.94 },
      '2B': { position_id: '2B', player_id: 4, player_name: '2B', x: 45.0, y: 115.0, depth_ft: 123, sprint_speed_fps: 26.5, reaction_delay_s: 0.26, route_efficiency: 0.93 },
      '3B': { position_id: '3B', player_id: 5, player_name: '3B', x: -60.5, y: 78.1, depth_ft: 99, sprint_speed_fps: 25.0, reaction_delay_s: 0.28, route_efficiency: 0.92 },
    };

    const sampleAt = (t: number) =>
      computeAllFielderPositions({
        activeFielderId: 'RF',
        activeStartStatcast: [122.0, 268.0],
        activeTargetStatcast: [130.0, 310.0, 0.0],
        elapsedTime: t,
        totalDuration: 2.6,
        isFielded: false,
        isGrounder: false,
        fielderProfiles: profiles,
        fieldingRoles,
        throws,
      });

    const criticalTimes = [2.6, 2.9, 3.9, 4.2, 5.1];
    for (const tc of criticalTimes) {
      const before = sampleAt(tc - 0.01);
      const atT = sampleAt(tc);
      const after = sampleAt(tc + 0.01);
      for (const id of ['RF', '2B', '3B'] as const) {
        const b = before.get(id)!;
        const m = atT.get(id)!;
        const a = after.get(id)!;
        const step1 = Math.hypot(m.scenePos[0] - b.scenePos[0], m.scenePos[2] - b.scenePos[2]);
        const step2 = Math.hypot(a.scenePos[0] - m.scenePos[0], a.scenePos[2] - m.scenePos[2]);
        assert.ok(
          step1 <= 0.45 && step2 <= 0.45,
          `Discontinuous jump for ${id} at t=${tc}: step1=${step1.toFixed(3)} ft, step2=${step2.toFixed(3)} ft`,
        );
      }
    }

    // Cutoff 2B faces RF once settled at the cutoff spot, then pivots toward 3B for the relay
    const facingOutfielder = sampleAt(3.8).get('2B')!;
    const facingThird = sampleAt(4.3).get('2B')!;
    const expectedToRF = Math.atan2(130.0 - 62.0, -(310.0 - 165.0));
    const expectedTo3B = Math.atan2(-63.64 - 62.0, -(63.64 - 165.0));
    assert.ok(
      Math.abs(facingOutfielder.headingAngle - expectedToRF) < 0.05,
      `Expected cutoff 2B facing RF while holding (${expectedToRF.toFixed(2)}), got ${facingOutfielder.headingAngle.toFixed(2)}`,
    );
    assert.ok(
      Math.abs(facingThird.headingAngle - expectedTo3B) < 0.05,
      `Expected cutoff 2B pivoted toward 3B for relay (${expectedTo3B.toFixed(2)}), got ${facingThird.headingAngle.toFixed(2)}`,
    );

    // Pursuer RF stops smoothly at interceptPoint on unfielded play and pivots toward cutoff 2B on release
    const rfLate = sampleAt(5.0).get('RF')!;
    assert.deepEqual(rfLate.scenePos, [130.0, 0.0, -310.0]);
    const expectedRfTo2B = Math.atan2(62.0 - 130.0, -(165.0 - 310.0));
    assert.ok(
      Math.abs(rfLate.headingAngle - expectedRfTo2B) < 0.05,
      `Expected RF pivoted toward cutoff 2B on release (${expectedRfTo2B.toFixed(2)}), got ${rfLate.headingAngle.toFixed(2)}`,
    );
  });

  it('falls back cleanly to baseline FIELDERS and default speeds when activeDefense profiles are omitted', () => {
    const atZero = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [10.0, 300.0, 0.0],
      elapsedTime: 0.0,
      totalDuration: 3.0,
      isFielded: true,
      isGrounder: false,
      fielderProfiles: undefined,
      fieldingRoles: undefined,
      throws: undefined,
    });
    assert.equal(atZero.size, 9);
    assert.deepEqual(atZero.get('CF')!.scenePos, [0.0, 0.0, -335.0]);
    assert.deepEqual(atZero.get('1B')!.scenePos, [63.3, 0.0, -81.0]);
    assert.deepEqual(atZero.get('2B')!.scenePos, [45.0, 0.0, -115.0]);
    assert.deepEqual(atZero.get('SS')!.scenePos, [-45.0, 0.0, -115.0]);
    assert.deepEqual(atZero.get('3B')!.scenePos, [-60.5, 0.0, -78.1]);
    assert.deepEqual(atZero.get('C')!.scenePos, [0.0, 0.0, 2.5]);

    const atMid = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [10.0, 300.0, 0.0],
      elapsedTime: 1.5,
      totalDuration: 3.0,
      isFielded: true,
      isGrounder: false,
    });
    for (const [id, state] of atMid.entries()) {
      assert.ok(
        Number.isFinite(state.scenePos[0]) &&
          Number.isFinite(state.scenePos[1]) &&
          Number.isFinite(state.scenePos[2]) &&
          Number.isFinite(state.headingAngle),
        `Expected finite coordinates for ${id}`,
      );
    }
    assert.notDeepEqual(atMid.get('CF')!.scenePos, [0.0, 0.0, -335.0]);
    assert.notDeepEqual(atMid.get('1B')!.scenePos, [63.3, 0.0, -81.0]);
  });

  it('ramps off-ball backup and zone-chase fielders via KinematicSegment with tauAccel=0.60', () => {
    const deepPlay = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeStartStatcast: [0.0, 335.0],
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 2.0,
      totalDuration: 3.0,
      isFielded: false,
      chaseSpeedFps: 28.0,
    });
    const lf = deepPlay.get('LF')!;
    const dx = 0.0 - -122.0;
    const dy = 435.0 - 268.0;
    const dist = Math.hypot(dx, dy);
    const targetX = -122.0 + (dx / dist) * 40.0;
    const targetY = 268.0 + (dy / dist) * 40.0;
    const expectedLf = evaluateFielderSegment(
      {
        startPos: [-122.0, 0.0, -268.0],
        targetPos: [targetX, 0.0, -targetY],
        startTime: 0.0,
        reactionDelay: 0.25,
        maxSprintFps: 0.65 * 28.0,
        effortFactor: 1.0,
        tauAccel: 0.60,
      },
      2.0,
    );
    assert.ok(
      Math.hypot(lf.scenePos[0] - expectedLf.position[0], lf.scenePos[2] - expectedLf.position[2]) < 1e-3,
      `Expected LF backup to match evaluateFielderSegment (got [${lf.scenePos[0].toFixed(2)}, ${lf.scenePos[2].toFixed(2)}], expected [${expectedLf.position[0].toFixed(2)}, ${expectedLf.position[2].toFixed(2)}])`,
    );

    const samples: [number, number, number, number][] = [
      [0.0, 0.0, 2.0, 0.0],
      [-10.0, 70.0, 0.0, 0.8],
      [-23.3, 163.5, 0.0, 2.04],
      [-40.0, 280.0, 0.0, 3.6],
    ];
    const zonePlay = computeAllFielderPositions({
      activeFielderId: 'LF',
      activeStartStatcast: [-122.0, 268.0],
      activeTargetStatcast: [-40.0, 280.0, 0.0],
      samples,
      elapsedTime: 1.2,
      totalDuration: 3.6,
      isFielded: true,
      isGrounder: true,
      chaseSpeedFps: 28.0,
    });
    const ss = zonePlay.get('SS')!;
    const ssMoved = Math.hypot(ss.scenePos[0] - -45.0, -ss.scenePos[2] - 115.0);
    // Exact tau=0.60 closed-form distance at tMove=0.95s, vCap=0.85*28=23.8 fps
    const expectedSsDist = 23.8 * (0.95 - 0.60 * (1.0 - Math.exp(-0.95 / 0.60)));
    assert.ok(
      Math.abs(ssMoved - expectedSsDist) < 0.25,
      `Expected SS zone chase to follow tau=0.60 ramp (~${expectedSsDist.toFixed(2)} ft), got ${ssMoved.toFixed(2)} ft`,
    );
  });

  it('replaces double-booked explicit base covers but does not auto-cover omitted bases when fieldingRoles is present', () => {
    const partial = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [110.0, 290.0, 0.0],
      elapsedTime: 4.5,
      totalDuration: 2.8,
      isFielded: false,
      isGrounder: false,
      fieldingRoles: {
        pursuer: 'RF',
        cutoff: { fielder_id: '2B', target: [62.0, 165.0], intended_base: '3B' },
        covers: {
          // Intentionally double-booked onto pursuer RF (should be replaced with default 1B)
          '1B': { fielder_id: 'RF', target: [63.64, 63.64] },
          // Intentionally omit 2B, 3B, HOME (no runner heading there -> must NOT sprint to those bags)
        },
      },
    });
    const distTo = (s: { scenePos: [number, number, number] }, x: number, y: number) =>
      Math.hypot(s.scenePos[0] - x, -s.scenePos[2] - y);

    assert.ok(distTo(partial.get('1B')!, 63.64, 63.64) < 0.2, 'Expected replacement 1B cover filled after skipping pursuer');
    assert.ok(distTo(partial.get('SS')!, -45.0, 115.0) <= 2.5, 'Expected SS not to sprint to omitted 2B bag');
    assert.ok(distTo(partial.get('3B')!, -60.5, 78.1) <= 2.5, 'Expected 3B not to sprint to omitted 3B bag');
    assert.ok(distTo(partial.get('C')!, 0.0, -2.5) <= 2.5, 'Expected C not to sprint to omitted HOME');
  });

  it('keeps 1B from chasing into 2B fielding spot when P covers 1B on a 1B-side grounder', () => {
    const play = computeAllFielderPositions({
      activeFielderId: '2B',
      activeStartStatcast: [45.0, 100.0],
      activeTargetStatcast: [55.0, 85.0, 0.0],
      elapsedTime: 1.4,
      totalDuration: 1.4,
      isFielded: true,
      isGrounder: true,
    });
    const b1 = play.get('1B')!;
    const p = play.get('P')!;
    const b1Moved = Math.hypot(b1.scenePos[0] - 63.3, -b1.scenePos[2] - 81.0);
    const pMoved = Math.hypot(p.scenePos[0] - 0.0, -p.scenePos[2] - 60.5);
    assert.ok(pMoved > 10.0, `Expected P breaking toward 1B bag, got ${pMoved.toFixed(2)} ft`);
    assert.ok(
      b1Moved <= 2.0 + 1e-4,
      `Expected 1B to hold shade (<= 2.0 ft) instead of chasing 2B grounder spot, got ${b1Moved.toFixed(2)} ft`,
    );
  });

  it('keeps fielder stationary when explicit sprint_speed_fps is 0.0 (no minimum speed clamping)', () => {
    const zeroSeg = evaluateFielderSegment(
      {
        startPos: [0.0, 0.0, -335.0],
        targetPos: [0.0, 0.0, -410.0],
        startTime: 0.0,
        reactionDelay: 0.2,
        maxSprintFps: 0.0,
        effortFactor: 1.0,
        tauAccel: 0.60,
      },
      3.0,
    );
    assert.deepEqual(zeroSeg.position, [0.0, 0.0, -335.0]);
    assert.equal(zeroSeg.speedFps, 0);
    assert.equal(zeroSeg.arrived, false);

    const zeroProfile = {
      position_id: 'CF',
      player_id: 8,
      player_name: 'Stationary',
      x: 0.0,
      y: 335.0,
      depth_ft: 335.0,
      sprint_speed_fps: 0.0,
      reaction_delay_s: 0.1,
      route_efficiency: 1.0,
    };
    const zeroUnfielded = computeAllFielderPositions({
      activeFielderId: 'CF',
      activeTargetStatcast: [0.0, 410.0, 0.0],
      elapsedTime: 3.0,
      totalDuration: 3.0,
      isFielded: false,
      fielderProfiles: {
        CF: zeroProfile,
        SS: { ...zeroProfile, position_id: 'SS', x: -45.0, y: 115.0, depth_ft: 123.5 },
      },
    });
    assert.deepEqual(zeroUnfielded.get('CF')!.scenePos, [0.0, 0.0, -335.0]);
    assert.equal(zeroUnfielded.get('CF')!.isArrived, false);
    assert.deepEqual(zeroUnfielded.get('SS')!.scenePos, [-45.0, 0.0, -115.0]);
  });

  it('clears CATCHING phase and keeps throw-release pivot heading on fielded plays with throws', () => {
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

    const preCatch = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: 4.58,
      totalDuration: 4.62,
      isFielded: true,
      throws,
    });
    assert.equal(preCatch.get('RF')?.phase, 'CATCHING');

    const postRelease = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: 4.8,
      totalDuration: 4.62,
      isFielded: true,
      throws,
    });
    const rf = postRelease.get('RF')!;
    const expectedHeading = Math.atan2(72.0 - 137.4, -195.0 - (-308.6));
    assert.notEqual(rf.phase, 'CATCHING');
    assert.notEqual(rf.phase, 'CAMPED_WAITING');
    assert.ok(
      Math.abs(rf.headingAngle - expectedHeading) < 1e-4,
      `Expected RF heading ${expectedHeading}, got ${rf.headingAngle}`,
    );

    const noThrow = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: 4.8,
      totalDuration: 4.62,
      isFielded: true,
    });
    assert.equal(noThrow.get('RF')?.phase, 'CATCHING');
  });

  it('prefers is_cutoff throw over non-cutoff throw when resolving cutoff incomingThrow target', () => {
    const states = computeAllFielderPositions({
      activeFielderId: 'RF',
      activeStartStatcast: [122.0, 268.0],
      activeTargetStatcast: [137.4, 308.6, 5.0],
      elapsedTime: 5.0,
      totalDuration: 4.62,
      isFielded: true,
      throws: [
        {
          thrower_id: 'SS',
          receiver_id: '2B',
          target_base: '2B',
          target_point: [0.0, 127.28, 3.0],
          is_cutoff: false,
          throw_start_time_s: 4.0,
          ball_arrival_time_s: 4.6,
          samples: [
            [-45.0, 115.0, 3.0, 4.0],
            [0.0, 127.28, 3.0, 4.6],
          ],
        },
        {
          thrower_id: 'RF',
          receiver_id: '2B',
          target_base: '2B',
          target_point: [72.0, 195.0, 3.0],
          is_cutoff: true,
          throw_start_time_s: 5.0,
          ball_arrival_time_s: 6.1,
          samples: [
            [137.4, 308.6, 5.0, 5.0],
            [72.0, 195.0, 3.0, 6.1],
          ],
        },
      ],
      fieldingRoles: {
        pursuer: 'RF',
        cutoff: { fielder_id: '2B', target: [72.0, 195.0], intended_base: '2B' },
        covers: { '2B': { fielder_id: 'SS', target: [0.0, 127.28] } },
      },
    });
    const cutoff = states.get('2B')!;
    const distToCutoff = Math.hypot(cutoff.scenePos[0] - 72.0, -cutoff.scenePos[2] - 195.0);
    const distToBag = Math.hypot(cutoff.scenePos[0] - 0.0, -cutoff.scenePos[2] - 127.28);
    assert.ok(
      distToCutoff < 1.0 && distToBag > 50.0,
      `Expected 2B at cutoff [72, 195], got (${cutoff.scenePos[0].toFixed(2)}, ${(-cutoff.scenePos[2]).toFixed(2)})`,
    );
  });

  it('prevents non-primary fielders from overlapping/colliding with primary pursuer or covering teammates', () => {
    const states = computeAllFielderPositions({
      activeFielderId: '1B',
      activeStartStatcast: [63.3, 81.0],
      activeTargetStatcast: [63.64, 63.64, 0.0],
      elapsedTime: 5.0,
      totalDuration: 1.0,
      isFielded: true,
      isGrounder: true,
      fieldingRoles: {
        pursuer: '1B',
        cutoff: null,
        covers: {
          '1B': { fielder_id: 'P', target: [63.64, 63.64] },
        },
      },
    });
    const first = states.get('1B')!;
    const pitcher = states.get('P')!;
    const sep = Math.hypot(
      first.scenePos[0] - pitcher.scenePos[0],
      first.scenePos[2] - pitcher.scenePos[2],
    );
    assert.ok(Math.hypot(first.scenePos[0] - 63.64, -first.scenePos[2] - 63.64) < 0.05);
    assert.ok(sep >= 2.99, `Expected >= 3.0 ft separation between 1B and P, got ${sep.toFixed(3)}`);
  });
});

