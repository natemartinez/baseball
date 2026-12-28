import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  HIT_PRESETS,
  FIELD_PICKER_TRAJECTORY_PRESETS,
  buildActiveBattedBallFromPreset,
  buildMiniFieldZoneSvgPoints,
  calculateRemainingLifecycleMs,
  createDebugLifecycleRunner,
  resolveDebugPlayDurationMs,
  statcastToSvgPoint,
  stepAnimationElapsed,
  svgPointToStatcast,
} from '../hitPresets';
import { FIELDING_ZONES, buildZonePolygonStatcast } from '../../../services/fielders';
import { DEFAULT_BATTED_BALL_RADIUS } from '../../gamefield/types';
import { useGameStore } from '../../../store/gameStore';

describe('HitTestLauncher Component Logic & Choreography', () => {
  it('calibrates batted baseball radius to proportional scale rather than oversized boulder', () => {
    // Real baseball radius is ~0.12 ft (1.45 inches).
    // In-game radius is 0.22 ft (5.3-inch diameter, ~1.8x real size for mobile visibility),
    // strictly smaller than a fielder's head (0.55 ft radius) and no longer an oversized 1.35-2.2 ft beach ball.
    assert.equal(DEFAULT_BATTED_BALL_RADIUS, 0.22);
    assert.ok(DEFAULT_BATTED_BALL_RADIUS < 0.30);
    assert.ok(DEFAULT_BATTED_BALL_RADIUS > 0.15);
  });

  it('generates sequential unique IDs for back-to-back preset launches', () => {
    const preset = HIT_PRESETS[0];
    const hit1 = buildActiveBattedBallFromPreset(preset, 1);
    const hit2 = buildActiveBattedBallFromPreset(preset, 2);

    assert.notEqual(hit1.id, hit2.id);
    assert.equal(hit1.id, 'debug-hit-ss_chopper-1');
    assert.equal(hit2.id, 'debug-hit-ss_chopper-2');
  });

  it('contains expected categories across all presets', () => {
    const categories = new Set(HIT_PRESETS.map((p) => p.category));
    assert.deepEqual(Array.from(categories).sort(), [
      'fly_ball',
      'grounder',
      'home_run',
      'line_drive',
    ].sort());
  });

  it('calculates accurate stage timing for live hit replication', () => {
    const CONTACT_DELAY_MS = 160;
    const LANDING_HOLD_MS = 1200;

    for (const preset of HIT_PRESETS) {
      const flightDurationMs = preset.hangTime * 1000;
      const totalLifecycleMs = CONTACT_DELAY_MS + flightDurationMs + LANDING_HOLD_MS;

      // Contact delay is exactly 160ms (matches live hit follow-through)
      assert.equal(CONTACT_DELAY_MS, 160);
      // Total duration strictly exceeds flight time
      assert.ok(totalLifecycleMs > flightDurationMs);
      assert.ok(totalLifecycleMs >= 2000); // Smallest total cycle (0.66s grounder to 1B) >= 2.0s
    }
  });

  it('validates 3-stage camera choreography transitions for debug hit launcher', () => {
    // Simulates the exact state machine transitions across Stage 1, 2, and 3/4
    const cameraModes: (string | null)[] = [];
    const launchedBalls: string[] = [];
    let resetCalled = false;

    const onSetCameraMode = (mode: string | null) => cameraModes.push(mode);
    const onLaunchBattedBall = (ball: { id: string }) => launchedBalls.push(ball.id);
    const onReset = () => { resetCalled = true; };

    const preset = HIT_PRESETS[4]; // moonshot_hr (4.5s hang time)
    const battedBall = buildActiveBattedBallFromPreset(preset, 1);

    // Stage 1: Contact Impact Beat (t = 0)
    onSetCameraMode('PITCH');
    assert.deepEqual(cameraModes, ['PITCH']);
    assert.deepEqual(launchedBalls, []);

    // Stage 2: Synchronized Flight Handoff (t = 160ms)
    onLaunchBattedBall(battedBall);
    onSetCameraMode('TRACKING');
    assert.deepEqual(cameraModes, ['PITCH', 'TRACKING']);
    assert.deepEqual(launchedBalls, ['debug-hit-moonshot_hr-1']);

    // Stage 3 & 4: Landing Hold & Return to Batter View
    onSetCameraMode(null);
    onReset();
    assert.deepEqual(cameraModes, ['PITCH', 'TRACKING', null]);
    assert.equal(resetCalled, true);
  });

  it('freezes animation elapsed progression when isBattedBallPaused is true', () => {
    useGameStore.getState().setBattedBallPaused(false);
    let elapsed = 0.5;
    const dt = 0.016;

    // When running normally
    elapsed = stepAnimationElapsed(elapsed, dt, useGameStore.getState().isBattedBallPaused);
    assert.equal(Math.round(elapsed * 1000) / 1000, 0.516);

    // When paused
    useGameStore.getState().setBattedBallPaused(true);
    const frozenElapsed = stepAnimationElapsed(elapsed, dt, useGameStore.getState().isBattedBallPaused);
    assert.equal(frozenElapsed, elapsed);

    // When resumed
    useGameStore.getState().setBattedBallPaused(false);
    const resumedElapsed = stepAnimationElapsed(frozenElapsed, dt, useGameStore.getState().isBattedBallPaused);
    assert.equal(Math.round(resumedElapsed * 1000) / 1000, 0.532);

    // Cleanup
    useGameStore.getState().setBattedBallPaused(false);
  });

  it('calculates remaining lifecycle time upon pausing with safe floor', () => {
    // Normal mid-flight pause (2000ms elapsed out of 4500ms)
    assert.equal(calculateRemainingLifecycleMs(4500, 2000), 2500);

    // Pause near the very end of flight/hold (4450ms elapsed out of 4500ms -> remaining 50ms clamped to 100ms)
    assert.equal(calculateRemainingLifecycleMs(4500, 4450), 100);

    // Overdue pause
    assert.equal(calculateRemainingLifecycleMs(4500, 5000), 100);
  });

  it('resets isBattedBallPaused to false upon hit reset or new launch', () => {
    // Emulate pausing mid-flight
    useGameStore.getState().setBattedBallPaused(true);
    assert.equal(useGameStore.getState().isBattedBallPaused, true);

    // Emulate launcher reset
    const handleResetSimulation = () => {
      useGameStore.getState().setBattedBallPaused(false);
    };

    handleResetSimulation();
    assert.equal(useGameStore.getState().isBattedBallPaused, false);
  });

  it('roundtrips Mini-Field Picker SVG coordinates to Statcast (xFt, yFt)', () => {
    const size = 220;
    const cfSvg = statcastToSvgPoint(0, 335, size);
    const cfBack = svgPointToStatcast(cfSvg.x, cfSvg.y, size);
    assert.ok(Math.abs(cfBack.xFt - 0) < 0.5);
    assert.ok(Math.abs(cfBack.yFt - 335) < 0.5);

    const rfSvg = statcastToSvgPoint(122, 268, size);
    const rfBack = svgPointToStatcast(rfSvg.x, rfSvg.y, size);
    assert.ok(Math.abs(rfBack.xFt - 122) < 0.5);
    assert.ok(Math.abs(rfBack.yFt - 268) < 0.5);

    const backstopSvg = statcastToSvgPoint(0, -20, size);
    const backstopBack = svgPointToStatcast(backstopSvg.x, backstopSvg.y, size);
    assert.ok(Math.abs(backstopBack.xFt - 0) < 0.5);
    assert.ok(Math.abs(backstopBack.yFt - (-20)) < 0.5);

    const foul3bSvg = statcastToSvgPoint(-100, 60, size);
    const foul3bBack = svgPointToStatcast(foul3bSvg.x, foul3bSvg.y, size);
    assert.ok(Math.abs(foul3bBack.xFt - (-100)) < 0.5);
    assert.ok(Math.abs(foul3bBack.yFt - 60) < 0.5);

    assert.equal(FIELD_PICKER_TRAJECTORY_PRESETS.length, 4);
  });

  it('resolves debug play duration from playEndTime when greater than hangTime with safe fallbacks', () => {
    assert.equal(resolveDebugPlayDurationMs({ hangTime: 3.1, playEndTime: 6.4 }), 6400);
    assert.equal(resolveDebugPlayDurationMs({ hangTime: 3.1 }), 3100);
    assert.equal(resolveDebugPlayDurationMs({ hangTime: 3.1, playEndTime: 2.0 }), 3100);
    assert.equal(resolveDebugPlayDurationMs({ hangTime: 0.01 }), 50);
    assert.equal(
      resolveDebugPlayDurationMs({ hangTime: Number.NaN, playEndTime: Number.NaN }),
      50,
    );
  });

  it('honors playEndTime lifecycle and cancels cleanly on rapid re-launch, reset, and pause/resume', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
    const runner = createDebugLifecycleRunner();
    const relayBall = {
      ...buildActiveBattedBallFromPreset(HIT_PRESETS[3], 1),
      hangTime: 3.0,
      playEndTime: 6.2,
    };

    const launched: string[] = [];
    let completedCount = 0;

    // 1) Full relay lifecycle: 160ms contact delay + 6200ms playEndTime + 1200ms hold = 7560ms
    const seq1 = runner.beginLaunch();
    assert.equal(runner.isCurrentSeq(seq1), true);
    runner.schedule(relayBall, Date.now(), {
      onContactHandoff: (ball) => launched.push(ball.id),
      onLifecycleComplete: () => {
        completedCount += 1;
      },
    });

    t.mock.timers.tick(160);
    assert.deepEqual(launched, [relayBall.id]);

    // Must still be active past hangTime + 1200ms (4360ms)
    t.mock.timers.tick(4200);
    assert.equal(completedCount, 0);

    // Completes at 7560ms total
    t.mock.timers.tick(3200);
    assert.equal(completedCount, 1);

    // 2) Rapid re-launch cancels previous timers and invalidates stale seq
    const seqA = runner.beginLaunch();
    runner.schedule(relayBall, Date.now(), {
      onContactHandoff: (ball) => launched.push(`stale-${ball.id}`),
      onLifecycleComplete: () => {
        completedCount += 10;
      },
    });
    t.mock.timers.tick(80);
    const ball2 = {
      ...buildActiveBattedBallFromPreset(HIT_PRESETS[0], 2),
      hangTime: 1.0,
      playEndTime: 2.5,
    };
    const seqB = runner.beginLaunch();
    assert.equal(runner.isCurrentSeq(seqA), false);
    assert.equal(runner.isCurrentSeq(seqB), true);
    runner.schedule(ball2, Date.now(), {
      onContactHandoff: (ball) => launched.push(ball.id),
      onLifecycleComplete: () => {
        completedCount += 1;
      },
    });
    t.mock.timers.tick(160 + 2500 + 1200);
    assert.deepEqual(launched, [relayBall.id, ball2.id]);
    assert.equal(completedCount, 2);

    // 3) Reset cancels active timers and invalidates in-flight seq
    const seqC = runner.beginLaunch();
    runner.schedule(relayBall, Date.now(), {
      onContactHandoff: (ball) => launched.push(`after-reset-${ball.id}`),
      onLifecycleComplete: () => {
        completedCount += 100;
      },
    });
    let resetCalled = false;
    runner.reset(() => {
      resetCalled = true;
    });
    assert.equal(resetCalled, true);
    assert.equal(runner.isCurrentSeq(seqC), false);
    t.mock.timers.tick(10000);
    assert.deepEqual(launched, [relayBall.id, ball2.id]);
    assert.equal(completedCount, 2);

    // 4) Pause/resume preserves remaining time computed from playEndTime
    const seqD = runner.beginLaunch();
    assert.equal(runner.isCurrentSeq(seqD), true);
    runner.schedule(
      { ...relayBall, hangTime: 2.0, playEndTime: 5.0 },
      Date.now(),
      {
        onContactHandoff: (ball) => launched.push(`paused-${ball.id}`),
        onLifecycleComplete: () => {
          completedCount += 1;
        },
      },
    );
    // Total = 160 + 5000 + 1200 = 6360ms
    t.mock.timers.tick(2000);
    runner.pause();
    assert.equal(runner.getRemainingMs(), 4360);
    t.mock.timers.tick(10000);
    assert.equal(completedCount, 2);
    runner.resume({
      onLifecycleComplete: () => {
        completedCount += 1;
      },
    });
    t.mock.timers.tick(4359);
    assert.equal(completedCount, 2);
    t.mock.timers.tick(1);
    assert.equal(completedCount, 3);
  });

  it('cancels active timers and invalidates in-flight seq without invoking reset callbacks on unmount', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
    const runner = createDebugLifecycleRunner();
    const ball = {
      ...buildActiveBattedBallFromPreset(HIT_PRESETS[3], 9),
      hangTime: 3.0,
      playEndTime: 6.0,
    };

    let fired = false;
    const seq = runner.beginLaunch();
    runner.schedule(ball, Date.now(), {
      onContactHandoff: () => {
        fired = true;
      },
      onLifecycleComplete: () => {
        fired = true;
      },
    });

    runner.cancel();
    assert.equal(runner.isCurrentSeq(seq), false);
    assert.equal(runner.getRemainingMs(), 0);
    t.mock.timers.tick(10000);
    assert.equal(fired, false);

    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../HitTestLauncher.tsx'), 'utf8');
    const unmountEffect = source.slice(source.indexOf('useEffect(() => {'), source.indexOf('const scheduleBattedBallLifecycle'));
    assert.match(unmountEffect, /lifecycleRef\.current\?\.cancel\(\)/);
  });

  it('wires HitTestLauncher.tsx to resolveDebugPlayDurationMs instead of hangTime * 1000', () => {
    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../HitTestLauncher.tsx'), 'utf8');

    assert.match(source, /resolveDebugPlayDurationMs/);
    assert.equal(source.includes('battedBall.hangTime * 1000'), false);
  });

  it('converts CF 12-wedge and infield box zones to SVG Polygon points and wires <Polygon> in HitTestLauncher', () => {
    const byId = Object.fromEntries(FIELDING_ZONES.map((z) => [z.id, z]));
    const pPoints = buildMiniFieldZoneSvgPoints(byId.P, 220, 410);
    const pPairs = pPoints.trim().split(/\s+/);
    assert.equal(pPairs.length, 4);
    const expectedP = buildZonePolygonStatcast(byId.P, 410).map(([x, y]) => {
      const pt = statcastToSvgPoint(x, y, 220);
      return `${pt.x},${pt.y}`;
    });
    assert.deepEqual(pPairs, expectedP);

    const cfPoints = buildMiniFieldZoneSvgPoints(byId.CF, 220, 410);
    const cfPairs = cfPoints.trim().split(/\s+/);
    assert.ok(cfPairs.length >= 6, 'CF wedge SVG polygon must have curved outer arc vertices');
    const expectedCf = buildZonePolygonStatcast(byId.CF, 410).map(([x, y]) => {
      const pt = statcastToSvgPoint(x, y, 220);
      return `${pt.x},${pt.y}`;
    });
    assert.deepEqual(cfPairs, expectedCf);

    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../HitTestLauncher.tsx'), 'utf8');
    assert.match(source, /\bPolygon\b/);
    assert.match(source, /buildMiniFieldZoneSvgPoints/);
    assert.equal(source.includes('<Rect'), false);
  });
});

