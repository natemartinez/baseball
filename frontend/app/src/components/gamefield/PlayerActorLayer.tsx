import React, { useEffect, useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import { useFrame } from '@react-three/fiber';

import { useGameStore } from '../../store/gameStore';
import { PlayerRig, type PlayerRigHandle } from './BatterModel';
import {
  MAX_OFFENSIVE_ACTORS,
  OFFENSIVE_ACTOR_SLOTS,
  createEmptyPlayerActors,
  derivePlayerActors,
  motionDuration,
  type PlayerActor,
  type PlayerActorRole,
} from './playerActorModel';
import {
  getRunnerIdlePosition,
  normalizeBaseId,
  type RunnerPathSample,
} from './baserunningPath';
import { DEFAULT_TEAM_UNIFORM, resolveTeamUniform, type TeamUniform } from './teamUniforms';

interface MotionRuntime {
  key: string;
  elapsed: number;
  duration: number;
  active: boolean;
}

function motionRuntimeKey(actor: PlayerActor): string | null {
  if (!actor.motion) return null;
  const m = actor.motion;
  return `${actor.playerId}:${m.startBase}>${m.endBase}:${m.reason}:${m.safe}:${m.loop}`;
}

function actorsChanged(next: PlayerActor[], previous: PlayerActor[]): boolean {
  if (next.length !== previous.length) return true;
  return next.some((actor, index) => {
    const old = previous[index];
    return (
      !old ||
      old.playerId !== actor.playerId ||
      old.role !== actor.role ||
      old.base !== actor.base ||
      old.team !== actor.team ||
      old.speed !== actor.speed ||
      old.batterSide !== actor.batterSide ||
      old.motion !== actor.motion ||
      old.path !== actor.path
    );
  });
}

export interface PlayerActorLayerProps {
  batterRigRef?: MutableRefObject<PlayerRigHandle | null>;
  batterRoleRef?: MutableRefObject<PlayerActorRole>;
  battingUniform?: TeamUniform;
  fieldingUniform?: TeamUniform;
}

/**
 * Persistent four-slot offensive actor layer.
 *
 * The same four PlayerRig objects stay mounted for the whole game. Batter ->
 * runner transitions only change actor descriptors and imperative rig state;
 * no new Three.js object is constructed or rendered for the switch.
 */
export function PlayerActorLayer({
  batterRigRef,
  batterRoleRef,
  battingUniform,
  fieldingUniform,
}: PlayerActorLayerProps) {
  const gameState = useGameStore((s) => s.gameState);
  const pendingResolution = useGameStore((s) => s.pendingResolution);
  const pitchPhase = useGameStore((s) => s.pitchPhase);

  const [actors, setActors] = useState<PlayerActor[]>(() => createEmptyPlayerActors());
  const actorsRef = useRef<PlayerActor[]>(actors);
  const rigRefs = useRef<Array<PlayerRigHandle | null>>([null, null, null, null]);
  const activeBatterSlotRef = useRef<number | null>(null);
  const runtimesRef = useRef<Array<MotionRuntime | null>>([null, null, null, null]);
  const initializedRef = useRef(false);
  const lastTransitionKeyRef = useRef<string | null>(null);
  const rigRefCallbacks = useRef(
    OFFENSIVE_ACTOR_SLOTS.map(
      (slot) => (handle: PlayerRigHandle | null) => {
        rigRefs.current[slot] = handle;
        if (handle && activeBatterSlotRef.current === slot && batterRigRef) {
          batterRigRef.current = handle;
        }
      },
    ),
  ).current;

  const syncBatterAssignments = (nextActors: PlayerActor[]) => {
    const batter = nextActors.find((actor) => actor.role === 'BATTER');
    if (batter && rigRefs.current[batter.slot]) {
      activeBatterSlotRef.current = batter.slot;
      if (batterRigRef) batterRigRef.current = rigRefs.current[batter.slot];
      if (batterRoleRef) batterRoleRef.current = 'BATTER';
      return;
    }
    activeBatterSlotRef.current = null;
    const activeRunner = nextActors.find((actor) => actor.role === 'RUNNER');
    if (batterRefIsAssigned(batterRigRef, batterRoleRef)) {
      if (batterRoleRef) batterRoleRef.current = activeRunner ? 'RUNNER' : 'INACTIVE';
      if (batterRigRef && !activeRunner) batterRigRef.current = null;
      return;
    }
    if (batterRoleRef) batterRoleRef.current = activeRunner ? 'RUNNER' : 'INACTIVE';
  };

  const applyActorsToRigs = (nextActors: PlayerActor[], previousActors: PlayerActor[]) => {
    for (const actor of nextActors) {
      const rig = rigRefs.current[actor.slot];
      if (!rig) continue;
      const previous = previousActors[actor.slot];
      if (actor.role === 'INACTIVE') {
        runtimesRef.current[actor.slot] = null;
        rig.setRole('INACTIVE');
        rig.setVisible(false);
        continue;
      }
      if (actor.role === 'BATTER') {
        runtimesRef.current[actor.slot] = null;
        rig.setRole('BATTER');
        rig.setRootPosition([0, 0, 0]);
        rig.setRootHeading(0);
        rig.setVisible(true);
        continue;
      }

      // RUNNER
      rig.setVisible(true);
      if (actor.motion && actor.path) {
        const key = motionRuntimeKey(actor);
        const existing = runtimesRef.current[actor.slot];
        if (!existing || existing.key !== key) {
          runtimesRef.current[actor.slot] = {
            key: key ?? String(actor.slot),
            elapsed: 0,
            duration: motionDuration(actor),
            active: true,
          };
          rig.setRole('RUNNER');
          const sample = actor.path.sampleAt(0);
          rig.setRootPosition(sample.position);
          rig.setRootHeading(sample.headingRad);
          rig.applyRunnerPose({ clockSec: 0, cadence: 9 });
        }
      } else {
        runtimesRef.current[actor.slot] = null;
        rig.setRole('RUNNER');
        const base = actor.base ?? normalizeBaseId('FIRST');
        const idle = getRunnerIdlePosition(base);
        rig.setRootPosition(idle);
        rig.setRootHeading(0);
        rig.applyRunnerPose({ clockSec: 0, cadence: 0, stride: 0 });
      }
      void previous;
    }
  };

  const commitActors = (next: PlayerActor[]) => {
    const previous = actorsRef.current;
    actorsRef.current = next;
    setActors(next);
    applyActorsToRigs(next, previous);
    syncBatterAssignments(next);
  };

  // Sync store state into actor descriptors. Per-frame motion never touches React state.
  useEffect(() => {
    const existing = actorsRef.current;
    const hasActiveMotion = existing.some((actor) => actor.role !== 'INACTIVE' && actor.motion !== null);

    if (pendingResolution) {
      if (pendingResolution.phase === 'AWAITING_RUNNER_DECISIONS' || pendingResolution.phase === 'AWAITING_REACTION') {
        if (gameState && (hasActiveMotion || !initializedRef.current)) {
          const steady = derivePlayerActors(
            { gameState, phase: 'IDLE', currentBatter: gameState.current_batter },
            existing,
          );
          initializedRef.current = true;
          if (hasActiveMotion || actorsChanged(steady, existing)) {
            commitActors(steady);
          }
        }
        return;
      }
      if (pendingResolution.phase === 'RESOLVED') {
        const transitionKey = [
          pendingResolution.play_id ?? '',
          pendingResolution.state_revision ?? pendingResolution.game_state?.state_revision ?? '',
          pendingResolution.phase,
        ].join(':');
        if (lastTransitionKeyRef.current === transitionKey) return;
        lastTransitionKeyRef.current = transitionKey;
        // Any lingering motion from a previous play is force-settled to the
        // authoritative pre-result state before starting this transition.
        const prior = hasActiveMotion && gameState
          ? derivePlayerActors(
              { gameState, phase: 'IDLE', currentBatter: gameState.current_batter },
              existing,
            )
          : existing;
        const transitionState = pendingResolution.game_state ?? gameState;
        const next = derivePlayerActors(
          {
            gameState: transitionState,
            currentBatter: transitionState?.current_batter ?? gameState?.current_batter,
            baserunning: pendingResolution.pitch_details?.baserunning ?? null,
            pitchResult: pendingResolution.pitch_details?.pitch_result ?? null,
            phase: 'REACTING',
          },
          prior,
        );
        commitActors(next);
        return;
      }
    }

    lastTransitionKeyRef.current = null;

    if (!gameState) {
      if (!initializedRef.current) {
        initializedRef.current = true;
        commitActors(createEmptyPlayerActors());
      }
      return;
    }

    // Force reconciliation against authoritative bases whenever a play settles:
    // retired/scored runners leave the field, runners still in game_state.bases
    // stay on their bags, and an inning change (empty bases) clears them all.
    const steady = derivePlayerActors(
      { gameState, phase: 'IDLE', currentBatter: gameState.current_batter },
      existing,
    );
    initializedRef.current = true;
    if (actorsChanged(steady, existing)) commitActors(steady);
  }, [gameState, pendingResolution, pitchPhase]);

  useEffect(() => {
    // When rigs mount after initial empty actors, re-apply current descriptors.
    if (actorsRef.current.some((actor) => actor.role !== 'INACTIVE')) {
      applyActorsToRigs(actorsRef.current, actorsRef.current);
      syncBatterAssignments(actorsRef.current);
    }
  }, []);

  useFrame((_state, delta) => {
    const dt = Math.min(Math.max(delta, 0), 0.1);
    const currentActors = actorsRef.current;

    for (const actor of currentActors) {
      if (actor.role !== 'RUNNER' || !actor.motion || !actor.path) continue;
      const runtime = runtimesRef.current[actor.slot];
      const rig = rigRefs.current[actor.slot];
      if (!runtime || !runtime.active || !rig) {
        continue;
      }
      runtime.elapsed += dt;
      const progress = Math.min(1, runtime.elapsed / Math.max(0.05, runtime.duration));
      const sample: RunnerPathSample = actor.path.sampleAt(progress);
      rig.setRootPosition(sample.position);
      rig.setRootHeading(sample.headingRad);
      rig.applyRunnerPose({
        clockSec: runtime.elapsed,
        cadence: 9,
        stride: actor.motion.safe ? 1 : 0.85,
      });
      if (progress >= 1) {
        runtime.active = false;
        if (actor.motion.postMotionRole === 'ACTIVE' && actor.base) {
          const idle = getRunnerIdlePosition(actor.base);
          rig.setRootPosition(idle);
          rig.setRootHeading(sample.headingRad);
          rig.applyRunnerPose({ clockSec: runtime.elapsed, cadence: 0, stride: 0 });
          actor.motion = null;
          actor.path = null;
        } else if (actor.motion.postMotionRole === 'HOLD') {
          // Keep the runner visible at the end of the out path through the
          // result beat; the steady-state reducer removes it with the next batter.
          rig.setRootPosition(sample.position);
          rig.setRootHeading(sample.headingRad);
          rig.applyRunnerPose({ clockSec: runtime.elapsed, cadence: 0, stride: 0 });
          actor.motion = null;
          actor.path = null;
        } else {
          rig.setRole('INACTIVE');
          rig.setVisible(false);
          actor.role = 'INACTIVE';
          actor.base = null;
          actor.motion = null;
          actor.path = null;
        }
      }
    }
  });

  return (
    <group name="player-actor-layer">
      {OFFENSIVE_ACTOR_SLOTS.map((slot) => {
        const actor = actors[slot];
        const uniform =
          (actor?.team
            ? resolveTeamUniform(actor.team)
            : actor?.role === 'BATTER'
              ? battingUniform ?? DEFAULT_TEAM_UNIFORM
              : fieldingUniform ?? DEFAULT_TEAM_UNIFORM);
        return (
          <PlayerRig
            key={slot}
            ref={rigRefCallbacks[slot]}
            batterSide={actor?.batterSide ?? 'R'}
            uniform={uniform}
            initialRole="INACTIVE"
            initialVisible={false}
          />
        );
      })}
    </group>
  );
}

function batterRefIsAssigned(
  batterRigRef?: MutableRefObject<PlayerRigHandle | null>,
  batterRoleRef?: MutableRefObject<PlayerActorRole>,
): boolean {
  return Boolean(batterRigRef?.current || (batterRoleRef?.current && batterRoleRef.current !== 'INACTIVE'));
}

export const PLAYER_ACTOR_POOL_SIZE = MAX_OFFENSIVE_ACTORS;
