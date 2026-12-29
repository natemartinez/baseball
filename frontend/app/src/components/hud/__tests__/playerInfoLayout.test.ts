import { describe, it } from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import {
  BATTER_HANDEDNESS_STATE_PROFILES,
  resolveBatterHandednessStateProfile,
  resolveInfoBoxHiddenOffset,
} from '../playerInfoLayout.ts';

describe('Player info box handedness state profiles', () => {
  it('places the batter box left and pitcher box right for right-handed batters', () => {
    const profile = resolveBatterHandednessStateProfile('R', 'R');
    assert.deepStrictEqual(profile, BATTER_HANDEDNESS_STATE_PROFILES.R);
    assert.equal(profile.batterSide, 'left');
    assert.equal(profile.pitcherSide, 'right');
    assert.equal(profile.batterSlideDirection, 'left');
    assert.equal(profile.pitcherSlideDirection, 'right');
  });

  it('places the batter box right and pitcher box left for left-handed batters', () => {
    const profile = resolveBatterHandednessStateProfile('L', 'R');
    assert.deepStrictEqual(profile, BATTER_HANDEDNESS_STATE_PROFILES.L);
    assert.equal(profile.batterSide, 'right');
    assert.equal(profile.pitcherSide, 'left');
    assert.equal(profile.batterSlideDirection, 'right');
    assert.equal(profile.pitcherSlideDirection, 'left');
  });

  it('resolves switch hitters against the pitcher throwing hand', () => {
    assert.equal(resolveBatterHandednessStateProfile('S', 'R').handedness, 'L');
    assert.equal(resolveBatterHandednessStateProfile('S', 'L').handedness, 'R');
  });

  it('defaults missing handedness to the right-handed profile', () => {
    assert.equal(resolveBatterHandednessStateProfile(undefined, undefined).handedness, 'R');
  });

  it('slides boxes outward past their screen edge', () => {
    assert.ok(resolveInfoBoxHiddenOffset('left', 240) < -240);
    assert.ok(resolveInfoBoxHiddenOffset('right', 240) > 240);
  });

  it('wires the profile, slide animation, and collapse toggles into the sim screen', () => {
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.match(screenSource, /resolveBatterHandednessStateProfile\(/);
    assert.match(screenSource, /resolveInfoBoxHiddenOffset\(/);
    assert.match(screenSource, /pitcherInfoSlideAnim/);
    assert.match(screenSource, /batterInfoSlideAnim/);
    assert.match(screenSource, /isPitchInfoHidden \? 1 : 0/);
    assert.match(screenSource, /isBatterInfoHidden \? 1 : 0/);
    assert.match(screenSource, /isPitchInfoCollapsed/);
    assert.match(screenSource, /isBatterInfoCollapsed/);
    assert.match(screenSource, /playerInfoTab/);
  });
});
