import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  DEFAULT_TEAM_UNIFORM,
  TEAM_UNIFORMS,
  resolveTeamUniform,
} from '../teamUniforms';

describe('Team uniforms', () => {
  it('resolves Mets and Yankees uniforms consistently by name or abbreviation', () => {
    assert.equal(resolveTeamUniform('New York Mets'), TEAM_UNIFORMS.METS);
    assert.equal(resolveTeamUniform('nym'), TEAM_UNIFORMS.METS);
    assert.equal(resolveTeamUniform('New York Yankees'), TEAM_UNIFORMS.YANKEES);
    assert.equal(resolveTeamUniform('NYY'), TEAM_UNIFORMS.YANKEES);
    assert.equal(resolveTeamUniform(undefined), DEFAULT_TEAM_UNIFORM);
    assert.equal(resolveTeamUniform('Some Other Team'), DEFAULT_TEAM_UNIFORM);
  });

  it('gives the two clubs clearly distinct jerseys, sleeves, and helmets', () => {
    const mets = TEAM_UNIFORMS.METS;
    const yankees = TEAM_UNIFORMS.YANKEES;
    assert.notEqual(mets.jersey, yankees.jersey);
    assert.notEqual(mets.sleeves, yankees.sleeves);
    assert.notEqual(mets.helmet, yankees.helmet);
    assert.equal(mets.sleeves, '#FF5910');
    assert.equal(yankees.helmet, '#0C2340');
  });

  it('passes the same team uniform to batters and fielders based on half-inning', () => {
    const scene = readFileSync(new URL('../FieldScene.tsx', import.meta.url), 'utf8');
    const fielder = readFileSync(new URL('../FielderLayer.tsx', import.meta.url), 'utf8');
    const batter = readFileSync(new URL('../BatterModel.tsx', import.meta.url), 'utf8');
    const screen = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );

    assert.match(scene, /uniform=\{fieldingUniform\}/);
    assert.match(scene, /uniform=\{battingUniform\}/);
    assert.match(fielder, /uniform\.jersey/);
    assert.match(fielder, /uniform\.helmet/);
    assert.match(batter, /uniform\.jersey/);
    assert.match(batter, /uniform\.sleeves/);
    assert.match(batter, /uniform\.helmet/);
    assert.match(screen, /resolveTeamUniform\(\s*isHomeBatting \? homeTeamName : awayTeamName/);
    assert.match(screen, /resolveTeamUniform\(\s*isHomeBatting \? awayTeamName : homeTeamName/);
  });
});
