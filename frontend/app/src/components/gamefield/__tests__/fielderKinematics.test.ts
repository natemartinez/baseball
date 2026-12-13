import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  statcastToScene,
  computeFielderPursuit,
  computeAllFielderPositions,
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

    // Deceleration phase: final 15% of sprint covers less distance than mid-sprint 15%
    const midStart = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.45,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    const midEnd = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 1.90,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    const nearStart = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 2.80,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    const nearEnd = computeFielderPursuit({
      startStatcast: [0.0, 330.0],
      targetStatcast: [20.0, 300.0, 0.0],
      elapsedTime: 3.25,
      totalDuration: 3.25,
      reactionDelay: 0.25,
    });
    assert.ok((nearEnd.progress - nearStart.progress) < (midEnd.progress - midStart.progress));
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
});

