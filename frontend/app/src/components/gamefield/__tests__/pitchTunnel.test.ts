import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import type { ActivePitchData } from '../types';
import {
  INITIAL_TUNNEL_REFERENCE_STATE,
  advanceTunnelReference,
  clearTunnelReference,
  resolveTunnelReferenceColor,
} from '../pitchTunnel';

const pitchA: ActivePitchData = {
  id: 'pitch-a',
  release: [-2.1, 5.9, -54.5],
  plate: [0.1, 2.5, 0],
  pfx: [-0.5, 1.3],
  flightTime: 0.4,
  trail: { family: 'FOUR_SEAM', color: '#E2E8F0', accentColor: '#38BDF8', width: 0.18 },
};

const pitchB: ActivePitchData = {
  id: 'pitch-b',
  release: [-1.9, 5.7, -54.5],
  plate: [-0.2, 1.7, 0],
  pfx: [-0.3, -1.0],
  flightTime: 0.44,
  trail: { family: 'KNUCKLE_CURVE', color: '#E62626', accentColor: '#FCA5A5', width: 0.24 },
};

function readFile(name: string): string {
  return readFileSync(new URL(`../${name}`, import.meta.url), 'utf8');
}

describe('Tunnel comparison reference lifecycle', () => {
  it('has no reference before any pitch completes', () => {
    assert.equal(INITIAL_TUNNEL_REFERENCE_STATE.reference, null);
    assert.equal(advanceTunnelReference(INITIAL_TUNNEL_REFERENCE_STATE, null), INITIAL_TUNNEL_REFERENCE_STATE);
  });

  it('never makes the active pitch its own reference', () => {
    const active = advanceTunnelReference(INITIAL_TUNNEL_REFERENCE_STATE, pitchA);
    assert.equal(active.reference, null);
    assert.equal(active.activeId, 'pitch-a');
    assert.equal(advanceTunnelReference(active, pitchA), active, 'same pitch id is a no-op');
  });

  it('promotes the pitch only when it completes and survives a repeat callback', () => {
    const active = advanceTunnelReference(INITIAL_TUNNEL_REFERENCE_STATE, pitchA);
    const completed = advanceTunnelReference(active, null);
    assert.equal(completed.reference, pitchA);
    assert.equal(completed.activeId, null);
    assert.equal(advanceTunnelReference(completed, null), completed, 'duplicate completion cannot advance twice');
  });

  it('keeps the previous pitch as reference during the next pitch, then replaces it', () => {
    const afterA = advanceTunnelReference(advanceTunnelReference(INITIAL_TUNNEL_REFERENCE_STATE, pitchA), null);
    const duringB = advanceTunnelReference(afterA, pitchB);
    assert.equal(duringB.reference, pitchA);
    assert.equal(duringB.activeId, 'pitch-b');
    const afterB = advanceTunnelReference(duringB, null);
    assert.equal(afterB.reference, pitchB);
    assert.equal(afterB.activeId, null);
  });

  it('clears the reference on mode reset', () => {
    const afterA = advanceTunnelReference(advanceTunnelReference(INITIAL_TUNNEL_REFERENCE_STATE, pitchA), null);
    assert.deepEqual(clearTunnelReference(afterA), INITIAL_TUNNEL_REFERENCE_STATE);
    assert.notEqual(clearTunnelReference(afterA), afterA);
  });

  it('uses the previous pitch family color with a neutral fallback', () => {
    assert.equal(resolveTunnelReferenceColor(pitchA), '#E2E8F0');
    assert.equal(resolveTunnelReferenceColor({ ...pitchA, trail: undefined }), '#94A3B8');
    assert.equal(resolveTunnelReferenceColor(null), '#94A3B8');
  });
});

describe('Tunnel comparison wiring', () => {
  it('is opt-in and disabled by default on the screen, web, and native field shells', () => {
    const screen = readFile('../../screens/BaseballSimScreen.tsx');
    assert.match(screen, /const TUNNEL_COMPARISON_ENABLED = false;/);
    assert.match(screen, /tunnelComparisonEnabled=\{TUNNEL_COMPARISON_ENABLED\}/);

    const web = readFile('../gamefield/GameField.tsx');
    const native = readFile('../gamefield/GameField.native.tsx');
    const types = readFile('../gamefield/types.ts');
    assert.match(web, /tunnelComparisonEnabled=\{tunnelComparisonEnabled\}/);
    assert.match(native, /tunnelComparisonEnabled=\{tunnelComparisonEnabled\}/);
    assert.match(types, /tunnelComparisonEnabled\?: boolean/);
  });

  it('renders one static reference line in FieldScene gated by camera, flag, and a target pitch', () => {
    const scene = readFile('../gamefield/FieldScene.tsx');
    assert.match(scene, /advanceTunnelReference/);
    assert.match(scene, /clearTunnelReference/);
    assert.match(scene, /tunnelComparisonEnabled/);
    assert.match(scene, /<PitchReferenceLine/);
    assert.match(scene, /tunnelReference\.path/);
    assert.match(scene, /breakPower:\s*breakPowerForFamily\(/);
    assert.match(scene, /cameraMode === 'PITCH'/);
    assert.match(scene, /PitchReferenceLine[\s\S]*?opacity=\{0\.25\}/);
  });
});
