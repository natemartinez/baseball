import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

describe('PlayerActorLayer pool wiring', () => {
  it('mounts one persistent four-slot PlayerRig pool keyed by slot id', () => {
    const source = readFileSync(new URL('../PlayerActorLayer.tsx', import.meta.url), 'utf8');
    assert.match(source, /OFFENSIVE_ACTOR_SLOTS\.map/);
    assert.match(source, /<PlayerRig[\s\S]*?key=\{slot\}/);
    assert.doesNotMatch(source, /key=\{actor\.(role|playerId)/);
    assert.doesNotMatch(source, /<BatterModel/);
    assert.match(source, /derivePlayerActors/);
    assert.match(source, /phase === 'AWAITING_RUNNER_DECISIONS'/);
    assert.match(source, /setRole\('RUNNER'\)/);
    assert.match(source, /applyRunnerPose/);
    assert.match(source, /useFrame/);
    assert.match(source, /initialRole="INACTIVE"/);
    assert.match(source, /initialVisible=\{false\}/);
  });

  it('keeps BattingLayer bat-only while PlayerActorLayer owns the player bodies', () => {
    const batting = readFileSync(new URL('../BattingLayer.tsx', import.meta.url), 'utf8');
    const scene = readFileSync(new URL('../FieldScene.tsx', import.meta.url), 'utf8');
    assert.doesNotMatch(batting, /<BatterModel[\s>]/);
    assert.doesNotMatch(batting, /<PlayerRig\s/);
    assert.match(batting, /batterRigRef\?\.current/);
    assert.match(batting, /batterRoleRef\.current === 'BATTER'/);
    assert.match(scene, /<PlayerActorLayer/);
    assert.match(scene, /<BattingLayer/);
    assert.doesNotMatch(scene, /<BatterModel/);
  });
});
