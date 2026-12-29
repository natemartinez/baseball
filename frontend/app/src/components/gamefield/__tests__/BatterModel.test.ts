import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  BATTER_COLORS,
  BATTER_HEAD_FACING_YAW,
  BATTER_MESH_DIMENSIONS,
  BATTER_MODEL_SCALE,
  resolveBatterHeadLocalYaw,
  resolveBatterPlacement,
} from '../batterPlacement';
import { DEFAULT_BAT_SPEC, aimPivot } from '../battingMath';
import { FIELDER_MODEL_SCALE } from '../FielderLayer';
import { BATTERS_BOX_LEFT_POS, BATTERS_BOX_RIGHT_POS } from '../fieldGeometry';

function worldPointFromLocal(
  placement: ReturnType<typeof resolveBatterPlacement>,
  local: [number, number, number],
): { x: number; y: number; z: number } {
  const s = BATTER_MODEL_SCALE;
  const lx = local[0] * s;
  const ly = local[1] * s;
  const lz = local[2] * s;
  const cos = Math.cos(placement.rotationY);
  const sin = Math.sin(placement.rotationY);
  return {
    x: placement.position[0] + lx * cos + lz * sin,
    y: placement.position[1] + ly,
    z: placement.position[2] - lx * sin + lz * cos,
  };
}

describe('BatterModel placement and wiring', () => {
  it('places right-handed batters in the left box facing home plate', () => {
    const placement = resolveBatterPlacement('R');
    assert.equal(placement.side, 'R');
    assert.equal(placement.box, 'LEFT');
    assert.equal(placement.rotationY, Math.PI / 2);
    // Stance anchor stays inside the left box but is nudged toward plate/back.
    assert.ok(placement.position[0] > BATTERS_BOX_LEFT_POS[0]);
    assert.ok(placement.position[0] < BATTERS_BOX_LEFT_POS[0] + 2.0);
    assert.ok(placement.position[2] > BATTERS_BOX_LEFT_POS[2]);
    assert.equal(placement.position[1], 0);
  });

  it('places left-handed batters in the right box facing home plate', () => {
    const placement = resolveBatterPlacement('L');
    assert.equal(placement.side, 'L');
    assert.equal(placement.box, 'RIGHT');
    assert.equal(placement.rotationY, -Math.PI / 2);
    assert.ok(placement.position[0] < BATTERS_BOX_RIGHT_POS[0]);
    assert.ok(placement.position[0] > BATTERS_BOX_RIGHT_POS[0] - 2.0);
    assert.equal(placement.position[1], 0);
  });

  it('lines the right-handed grip up with the rest bat handle pivot', () => {
    const placement = resolveBatterPlacement('R');
    const expected = aimPivot({ x: 0, y: 2.5, z: 0 }, DEFAULT_BAT_SPEC);
    const actual = worldPointFromLocal(placement, placement.gripLocal);
    assert.ok(Math.abs(actual.x - expected.x) < 0.01, `x ${actual.x} vs ${expected.x}`);
    assert.ok(Math.abs(actual.y - expected.y) < 0.01, `y ${actual.y} vs ${expected.y}`);
    assert.ok(Math.abs(actual.z - expected.z) < 0.01, `z ${actual.z} vs ${expected.z}`);
  });

  it('lines the left-handed grip up with the mirrored rest bat handle pivot', () => {
    const placement = resolveBatterPlacement('L');
    const expectedR = aimPivot({ x: 0, y: 2.5, z: 0 }, DEFAULT_BAT_SPEC);
    const expected = { x: -expectedR.x, y: expectedR.y, z: expectedR.z };
    const actual = worldPointFromLocal(placement, placement.gripLocal);
    assert.ok(Math.abs(actual.x - expected.x) < 0.01, `x ${actual.x} vs ${expected.x}`);
    assert.ok(Math.abs(actual.y - expected.y) < 0.01, `y ${actual.y} vs ${expected.y}`);
    assert.ok(Math.abs(actual.z - expected.z) < 0.01, `z ${actual.z} vs ${expected.z}`);
  });

  it('stacks the two hands near the grip center', () => {
    const placement = resolveBatterPlacement('R');
    assert.equal(placement.handPositions.length, 2);
    for (const hand of placement.handPositions) {
      const dx = hand[0] - placement.gripLocal[0];
      const dy = hand[1] - placement.gripLocal[1];
      const dz = hand[2] - placement.gripLocal[2];
      assert.ok(Math.hypot(dx, dy, dz) < 0.25);
    }
  });

  it('faces the head and cap toward the mound for both handedness sides', () => {
    assert.equal(BATTER_HEAD_FACING_YAW, Math.PI);
    for (const side of ['R', 'L'] as const) {
      const placement = resolveBatterPlacement(side);
      for (const torsoYaw of [0, 0.3, -0.2]) {
        const worldYaw =
          placement.rotationY +
          torsoYaw +
          resolveBatterHeadLocalYaw(placement, torsoYaw);
        const normalized = Math.atan2(Math.sin(worldYaw), Math.cos(worldYaw));
        assert.ok(
          Math.abs(Math.abs(normalized) - Math.PI) < 1e-9,
          `${side} world yaw should face pitcher, got ${worldYaw}`,
        );
        assert.ok(Math.abs(Math.sin(worldYaw)) < 1e-9);
        assert.ok(Math.cos(worldYaw) < -0.999999);
      }
    }
    const source = readFileSync(new URL('../BatterModel.tsx', import.meta.url), 'utf8');
    assert.match(source, /ref=\{headPivotRef\}/);
    assert.match(source, /resolveBatterHeadLocalYaw\(\s*placement,\s*pose\.torsoYaw/);
  });

  it('adds a short neck connector bridging the torso top and head bottom', () => {
    const { neck, torso, head } = BATTER_MESH_DIMENSIONS;
    const torsoTop = torso.position[1] + torso.height / 2;
    const headBottom = head.position[1] - head.radius;
    assert.ok(neck.height > 0.3 && neck.height <= 0.6, 'neck stays short');
    assert.ok(neck.position[1] + neck.height / 2 >= torsoTop);
    assert.ok(neck.position[1] - neck.height / 2 <= headBottom + 0.05);
    assert.ok(neck.radiusTop < torso.radiusTop);
    assert.ok(neck.radiusTop < head.radius);
    const source = readFileSync(new URL('../BatterModel.tsx', import.meta.url), 'utf8');
    assert.match(source, /neck\.position/);
    assert.match(source, /args=\{\[\s*neck\.radiusTop,\s*neck\.radiusBottom,\s*neck\.height/s);
  });

  it('defaults to a right-handed stance and matches the fielder model scale', () => {
    const placement = resolveBatterPlacement(undefined);
    assert.equal(placement.side, 'R');
    assert.equal(BATTER_MODEL_SCALE, FIELDER_MODEL_SCALE);
    assert.ok(BATTER_MESH_DIMENSIONS.torso.height > 0);
    assert.ok(BATTER_MESH_DIMENSIONS.head.radius > 0);
    assert.ok(BATTER_COLORS.jersey);
  });

  it('mounts persistent PlayerRig actors through PlayerActorLayer while BattingLayer drives the batter pose', () => {
    const sceneSource = readFileSync(new URL('../FieldScene.tsx', import.meta.url), 'utf8');
    const layerSource = readFileSync(new URL('../BattingLayer.tsx', import.meta.url), 'utf8');
    const actorLayerSource = readFileSync(new URL('../PlayerActorLayer.tsx', import.meta.url), 'utf8');
    const rigSource = readFileSync(new URL('../BatterModel.tsx', import.meta.url), 'utf8');
    assert.match(sceneSource, /<BattingLayer/);
    assert.match(sceneSource, /<PlayerActorLayer/);
    assert.match(sceneSource, /showBat=\{cameraMode === 'PITCH'\}/);
    assert.doesNotMatch(sceneSource, /<BatterModel/);
    assert.doesNotMatch(layerSource, /<BatterModel/);
    assert.doesNotMatch(layerSource, /import \{ BatterModel/);
    assert.match(layerSource, /applyBatterPose\(pose\)/);
    assert.match(layerSource, /batterRigRef\.current/);
    assert.match(layerSource, /batterRoleRef\.current === 'BATTER'/);
    assert.match(layerSource, /solveBatterPose\(/);
    assert.match(actorLayerSource, /OFFENSIVE_ACTOR_SLOTS\.map/);
    assert.match(actorLayerSource, /<PlayerRig[\s\S]*?key=\{slot\}/);
    assert.doesNotMatch(actorLayerSource, /<BatterModel/);
    assert.match(rigSource, /export const PlayerRig/);
    assert.match(rigSource, /export const BatterModel = PlayerRig/);
    assert.match(rigSource, /applyRunnerPose/);
    assert.match(rigSource, /setRootPosition/);
    assert.match(rigSource, /setRole\(role: PlayerActorRole\)/);
  });
});
