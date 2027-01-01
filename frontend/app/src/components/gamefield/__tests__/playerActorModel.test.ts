import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import type { Bases, GameState } from '../../../types/api';
import {
  MAX_OFFENSIVE_ACTORS,
  activePlayerActors,
  actorAtBase,
  createEmptyPlayerActors,
  derivePlayerActors,
  motionDuration,
  type PlayerActor,
  type PlayerActorInput,
} from '../playerActorModel';
import { buildRunnerPath } from '../baserunningPath';

function runner(id: number, name: string, speed?: number) {
  return {
    id,
    name,
    jersey_number: id,
    position: 'CF',
    team: 'Away',
    ...(speed !== undefined ? { speed } : {}),
  };
}

function batter(id: number, name: string, speed?: number) {
  return {
    id,
    name,
    jersey_number: id,
    position: 'RF',
    team: 'Away',
    ...(speed !== undefined ? { speed } : {}),
    handedness: 'R' as const,
    power: 70,
    contact: 70,
    vision: 70,
    traits: [],
    zone_xwoba: {},
    stats: { at_bats: 0, hits: 0, rbis: 0, home_runs: 0, runs: 0, grounded_into_double_play: 0 },
  };
}

function bases(first: ReturnType<typeof runner> | null, second = null as ReturnType<typeof runner> | null, third = null as ReturnType<typeof runner> | null): Bases {
  return { first, second, third };
}

function makeState(b: Bases, current = batter(99, 'Current'), outs = 0): GameState {
  return {
    inning: 1,
    top_bottom: 'TOP',
    outs,
    balls: 0,
    strikes: 0,
    score: { home: 0, away: 0 },
    bases: b,
    current_batter: current,
    current_pitcher: {} as never,
    game_over: false,
    home_team: 'Home',
    away_team: 'Away',
  };
}

function input(overrides: Partial<PlayerActorInput>): PlayerActorInput {
  return {
    gameState: makeState(bases(null, null, null)),
    phase: 'IDLE',
    ...overrides,
  };
}

function activeKeys(actors: PlayerActor[]) {
  return activePlayerActors(actors).map((actor) => `${actor.role}:${actor.playerId}:${actor.base ?? '-'}`).sort();
}

describe('playerActorModel', () => {
  it('derives at most four offensive actors from bases-loaded state plus batter', () => {
    const actors = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'First'), runner(2, 'Second'), runner(3, 'Third')),
          batter(4, 'Batter'),
        ),
      }),
    );
    assert.equal(actors.length, MAX_OFFENSIVE_ACTORS);
    assert.equal(activePlayerActors(actors).length, 4);
    assert.equal(actorAtBase(actors, 'FIRST')?.playerId, 1);
    assert.equal(actorAtBase(actors, 'SECOND')?.playerId, 2);
    assert.equal(actorAtBase(actors, 'THIRD')?.playerId, 3);
    assert.ok(actors.some((actor) => actor.role === 'BATTER' && actor.playerId === 4));
    assert.deepEqual(activeKeys(actors), [
      'BATTER:4:-',
      'RUNNER:1:FIRST',
      'RUNNER:2:SECOND',
      'RUNNER:3:THIRD',
    ]);
  });

  it('transitions all four offensive actors during a bases-loaded single without spawning next batter', () => {
    const previous = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'First'), runner(2, 'Second'), runner(3, 'Third')),
          batter(4, 'Batter'),
        ),
      }),
    );
    const finalState = makeState(
      bases(runner(4, 'Batter'), runner(1, 'First'), runner(2, 'Second')),
      batter(99, 'Next Batter'),
    );
    const actors = derivePlayerActors(
      input({
        gameState: finalState,
        phase: 'REACTING',
        baserunning: {
          runs: 1,
          rbi: 1,
          outs_recorded: 0,
          events: [
            { runner_id: 3, start_base: 'third', end_base: 'HOME', reason: 'hit_advance', safe: true },
            { runner_id: 2, start_base: 'second', end_base: 'third', reason: 'hit_advance', safe: true },
            { runner_id: 1, start_base: 'first', end_base: 'second', reason: 'hit_advance', safe: true },
          ],
          run_scorers: [{ id: 3, name: 'Third' }],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );

    assert.equal(actors.length, 4);
    assert.equal(activePlayerActors(actors).length, 4);
    assert.equal(actors.some((actor) => actor.playerId === 99 && actor.role === 'BATTER'), false);
    const batterActor = actors.find((actor) => actor.playerId === 4);
    assert.ok(batterActor);
    assert.equal(batterActor?.role, 'RUNNER');
    assert.equal(batterActor?.motion?.startBase, 'HOME');
    assert.equal(batterActor?.motion?.endBase, 'FIRST');
    assert.equal(batterActor?.motion?.postMotionRole, 'ACTIVE');
    assert.deepEqual(batterActor?.path?.points[0], [0, 0, 0]);

    const scorer = actors.find((actor) => actor.playerId === 3);
    assert.equal(scorer?.motion?.startBase, 'THIRD');
    assert.equal(scorer?.motion?.endBase, 'HOME');
    assert.equal(scorer?.motion?.postMotionRole, 'INACTIVE');
  });

  it('falls back to pre/post bases diff when the batter-runner event is missing', () => {
    const previous = derivePlayerActors(
      input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
    );
    const actors = derivePlayerActors(
      input({
        gameState: makeState(bases(runner(4, 'Batter'), null, null), batter(99, 'Next')),
        phase: 'REACTING',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 0,
          events: [],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    const batterActor = actors.find((actor) => actor.playerId === 4);
    assert.equal(batterActor?.motion?.startBase, 'HOME');
    assert.equal(batterActor?.motion?.endBase, 'FIRST');
    assert.equal(batterActor?.role, 'RUNNER');
  });

  it('uses an explicit home-run loop and removes the scorer after the loop', () => {
    const previous = derivePlayerActors(
      input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
    );
    const actors = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next')),
        phase: 'REACTING',
        baserunning: {
          runs: 1,
          rbi: 1,
          outs_recorded: 0,
          events: [{ runner_id: 4, start_base: null, end_base: 'HOME', reason: 'home_run', safe: true }],
          run_scorers: [{ id: 4, name: 'Batter' }],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    const batterActor = actors.find((actor) => actor.playerId === 4);
    assert.equal(batterActor?.motion?.loop, true);
    assert.equal(batterActor?.motion?.postMotionRole, 'INACTIVE');
    assert.ok((batterActor?.path?.totalLength ?? 0) > 350);
  });

  it('freezes actor roles and motion while manual runner decisions are pending', () => {
    const previous = derivePlayerActors(
      input({
        gameState: makeState(bases(runner(1, 'First'), null, null), batter(4, 'Batter')),
        phase: 'IDLE',
      }),
    );
    const frozen = derivePlayerActors(
      input({
        gameState: makeState(bases(null, runner(4, 'Batter'), null), batter(99, 'Next')),
        phase: 'AWAITING_RUNNER_DECISIONS',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 0,
          events: [{ runner_id: 4, start_base: 'HOME', end_base: 'SECOND', reason: 'extra_base', safe: true }],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    assert.deepEqual(activeKeys(frozen), activeKeys(previous));
    assert.equal(frozen.some((actor) => actor.motion !== null), false);
  });

  it('reuses released slots for the next batter once settled and keeps max four active', () => {
    const previous = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'First'), runner(2, 'Second'), runner(3, 'Third')),
          batter(4, 'Batter'),
        ),
      }),
    );
    const finalState = makeState(
      bases(runner(5, 'Next Runner'), runner(1, 'First'), runner(2, 'Second')),
      batter(99, 'Next Batter'),
    );
    const settled = derivePlayerActors(
      input({ gameState: finalState, phase: 'IDLE' }),
      previous,
    );
    assert.equal(settled.length, MAX_OFFENSIVE_ACTORS);
    assert.equal(activePlayerActors(settled).length, 4);
    assert.equal(settled.some((actor) => actor.playerId === 99 && actor.role === 'BATTER'), true);
    assert.equal(settled.some((actor) => actor.playerId === 3), false);
    const baseRunnerSlots = activePlayerActors(settled)
      .filter((actor) => actor.role === 'RUNNER')
      .map((actor) => actor.slot);
    assert.equal(new Set(baseRunnerSlots).size, 3);
  });

  it('transitions the batter to a runner on a fair ball in play even when out', () => {
    const previous = derivePlayerActors(
      input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
    );
    const duringResult = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Batter')),
        phase: 'REACTING',
        pitchResult: 'IN_PLAY_OUT',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 1,
          events: [{ runner_id: 4, start_base: null, end_base: null, reason: 'batter_out', safe: false }],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    const runner = duringResult.find((actor) => actor.playerId === 4);
    assert.equal(runner?.role, 'RUNNER');
    assert.equal(runner?.motion?.startBase, 'HOME');
    assert.equal(runner?.motion?.endBase, 'FIRST');
    assert.equal(runner?.motion?.safe, false);
    assert.equal(runner?.motion?.postMotionRole, 'HOLD');
    assert.ok((runner?.path?.totalLength ?? 0) > 89);
    assert.equal(duringResult.some((actor) => actor.playerId === 99 && actor.role === 'BATTER'), false);

    const afterReveal = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Batter')),
        phase: 'IDLE',
      }),
      duringResult,
    );
    assert.equal(afterReveal.some((actor) => actor.playerId === 4), false);
    assert.equal(afterReveal.some((actor) => actor.playerId === 99 && actor.role === 'BATTER'), true);
  });

  it('transitions the batter for in-play outs without a batter event or double plays', () => {
    const previous = derivePlayerActors(
      input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
    );
    const noEvent = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Batter')),
        phase: 'REACTING',
        pitchResult: 'IN_PLAY_OUT',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 1,
          events: [],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    assert.equal(noEvent.find((actor) => actor.playerId === 4)?.role, 'RUNNER');
    assert.equal(noEvent.find((actor) => actor.playerId === 4)?.motion?.safe, false);

    const doublePlay = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Batter')),
        phase: 'REACTING',
        pitchResult: 'DOUBLE_PLAY',
        baserunning: null,
      }),
      previous,
    );
    assert.equal(doublePlay.find((actor) => actor.playerId === 4)?.role, 'RUNNER');
    assert.equal(doublePlay.find((actor) => actor.playerId === 4)?.motion?.endBase, 'FIRST');
    assert.equal(doublePlay.find((actor) => actor.playerId === 4)?.motion?.postMotionRole, 'HOLD');
  });

  it('keeps the batter at the plate for fouls, strikes, and balls without contact', () => {
    for (const pitchResult of ['FOUL', 'CALLED_STRIKE', 'SWINGING_STRIKE', 'BALL']) {
      const previous = derivePlayerActors(
        input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
      );
      const duringResult = derivePlayerActors(
        input({
          gameState: makeState(bases(null, null, null), batter(4, 'Batter')),
          phase: 'REACTING',
          pitchResult,
          baserunning: {
            runs: 0,
            rbi: 0,
            outs_recorded: 0,
            events: [],
            run_scorers: [],
            out_runners: [],
            double_play: false,
            fielders_choice: false,
            error: null,
            sac_fly: false,
            result_override: null,
          },
        }),
        previous,
      );
      const batterActor = duringResult.find((actor) => actor.playerId === 4);
      assert.equal(batterActor?.role, 'BATTER', `${pitchResult} should stay a batter`);
      assert.equal(batterActor?.motion, null, `${pitchResult} should not move`);
    }
  });

  it('uses a home-run loop when a home run has no event or run_scorers entry', () => {
    const previous = derivePlayerActors(
      input({ gameState: makeState(bases(null, null, null), batter(4, 'Batter')) }),
    );
    const duringResult = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Batter')),
        phase: 'REACTING',
        pitchResult: 'HOME_RUN',
        baserunning: null,
      }),
      previous,
    );
    const runner = duringResult.find((actor) => actor.playerId === 4);
    assert.equal(runner?.role, 'RUNNER');
    assert.equal(runner?.motion?.loop, true);
    assert.equal(runner?.motion?.postMotionRole, 'INACTIVE');
  });

  it('carries Player speed from current batter and base runners into actors and transitions', () => {
    const steady = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'Slow', 35), runner(2, 'Fast', 92)),
          batter(4, 'Average', 55.2),
        ),
      }),
    );
    assert.equal(activePlayerActors(steady).find((a) => a.playerId === 4)?.speed, 55.2);
    assert.equal(activePlayerActors(steady).find((a) => a.playerId === 1)?.speed, 35);
    assert.equal(activePlayerActors(steady).find((a) => a.playerId === 2)?.speed, 92);

    const out = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'Slow', 35), runner(2, 'Fast', 92)),
          batter(99, 'Next', 60),
        ),
        phase: 'REACTING',
        pitchResult: 'IN_PLAY_OUT',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 1,
          events: [{ runner_id: 4, start_base: null, end_base: null, reason: 'batter_out', safe: false }],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      steady,
    );
    assert.equal(out.find((a) => a.playerId === 4)?.speed, 55.2);
    assert.equal(out.find((a) => a.playerId === 4)?.role, 'RUNNER');
  });

  it('derives 3D runner duration from the Player speed rating', () => {
    const path = buildRunnerPath({ fromBase: 'HOME', toBase: 'FIRST' });
    const actor = (speed: number | null) => ({
      speed,
      path,
      motion: {
        startBase: 'HOME',
        endBase: 'FIRST',
        reason: 'batter_runner',
        safe: true,
        loop: false,
        postMotionRole: 'ACTIVE',
      },
    } as unknown as PlayerActor);
    const slow = motionDuration(actor(30));
    const fast = motionDuration(actor(95));
    assert.ok(slow > fast + 0.4, `slow ${slow}s should be slower than fast ${fast}s`);
    assert.ok(fast > 3.5 && fast < 4.5, `fast duration ${fast}s`);
    assert.ok(slow > 4.3 && slow < 5.2, `slow duration ${slow}s`);

    const fallback = motionDuration(actor(null));
    const average = motionDuration(actor(65));
    assert.equal(fallback, average);

    const existingRunnerPath = buildRunnerPath({ fromBase: 'FIRST', toBase: 'SECOND' });
    const slowExisting = motionDuration({
      speed: 30,
      path: existingRunnerPath,
      motion: {
        startBase: 'FIRST',
        endBase: 'SECOND',
        reason: 'hit_advance',
        safe: true,
        loop: false,
        postMotionRole: 'ACTIVE',
      },
    } as unknown as PlayerActor);
    const fastExisting = motionDuration({
      speed: 95,
      path: existingRunnerPath,
      motion: {
        startBase: 'FIRST',
        endBase: 'SECOND',
        reason: 'hit_advance',
        safe: true,
        loop: false,
        postMotionRole: 'ACTIVE',
      },
    } as unknown as PlayerActor);
    assert.ok(slowExisting > fastExisting + 0.3);
  });

  it('force-reconciles an out batter-runner while preserving runners on other bases', () => {
    const previous = derivePlayerActors(
      input({
        gameState: makeState(
          bases(null, runner(2, 'Second', 70), runner(3, 'Third', 65)),
          batter(4, 'Batter', 55),
        ),
      }),
    );
    const duringOut = derivePlayerActors(
      input({
        gameState: makeState(
          bases(null, runner(2, 'Second', 70), runner(3, 'Third', 65)),
          batter(99, 'Next Batter', 60),
        ),
        phase: 'REACTING',
        pitchResult: 'IN_PLAY_OUT',
        baserunning: {
          runs: 0,
          rbi: 0,
          outs_recorded: 1,
          events: [{ runner_id: 4, start_base: null, end_base: null, reason: 'batter_out', safe: false }],
          run_scorers: [],
          out_runners: [],
          double_play: false,
          fielders_choice: false,
          error: null,
          sac_fly: false,
          result_override: null,
        },
      }),
      previous,
    );
    assert.equal(duringOut.find((actor) => actor.playerId === 4)?.role, 'RUNNER');

    const settled = derivePlayerActors(
      input({
        gameState: makeState(
          bases(null, runner(2, 'Second', 70), runner(3, 'Third', 65)),
          batter(99, 'Next Batter', 60),
        ),
        phase: 'IDLE',
      }),
      duringOut,
    );
    assert.equal(settled.some((actor) => actor.playerId === 4), false);
    assert.deepEqual(activeKeys(settled), [
      'BATTER:99:-',
      'RUNNER:2:SECOND',
      'RUNNER:3:THIRD',
    ]);
  });

  it('clears all base actors on an inning turn-over and leaves only the new batter', () => {
    const previous = derivePlayerActors(
      input({
        gameState: makeState(
          bases(runner(1, 'First', 70), runner(2, 'Second', 70), runner(3, 'Third', 70)),
          batter(4, 'Batter', 55),
        ),
      }),
    );
    const nextInning = derivePlayerActors(
      input({
        gameState: makeState(bases(null, null, null), batter(99, 'Next Inning Batter', 60)),
        phase: 'IDLE',
      }),
      previous,
    );
    assert.deepEqual(activeKeys(nextInning), ['BATTER:99:-']);
    assert.equal(nextInning.some((actor) => actor.role === 'RUNNER'), false);
  });

  it('handles empty state without creating actors', () => {
    const actors = derivePlayerActors(input({ gameState: null, phase: 'IDLE' }), createEmptyPlayerActors());
    assert.equal(activePlayerActors(actors).length, 0);
    assert.equal(actors.length, 4);
  });
});
