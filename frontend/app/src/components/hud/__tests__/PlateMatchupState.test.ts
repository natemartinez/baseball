import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  PLATE_MATCHUP_HEIGHT,
  PLATE_MATCHUP_PREVIOUS_HEIGHT,
  PLATE_MATCHUP_TIMING,
  buildAtBatKey,
  computePlateMatchupTop,
  resolvePlateMatchupPhase,
} from '../plateMatchupState.ts';

describe('Plate Matchup Overlay State & Geometry', () => {
  it('lowers the plate matchup height by 33% from 110px to 74px', () => {
    assert.equal(PLATE_MATCHUP_PREVIOUS_HEIGHT, 110);
    assert.equal(PLATE_MATCHUP_HEIGHT, 74);
  });

  it('builds distinct at-bat keys when batter, pitcher, inning, or outs change', () => {
    const base = {
      inning: 1,
      top_bottom: 'TOP',
      outs: 0,
      current_batter: { id: 10, name: 'Batter A' },
      current_pitcher: { id: 20, name: 'Pitcher X' },
    };
    const k1 = buildAtBatKey(base);
    const k2 = buildAtBatKey({ ...base, current_batter: { id: 11, name: 'Batter B' } });
    const k3 = buildAtBatKey({ ...base, outs: 1 });
    const k4 = buildAtBatKey({ ...base, inning: 2 });

    assert.ok(k1);
    assert.notEqual(k1, k2);
    assert.notEqual(k1, k3);
    assert.notEqual(k1, k4);
    assert.equal(buildAtBatKey(null), null);
  });

  it('sequences Quick Player Info -> fade out -> Matchup Winner -> hidden', () => {
    const start = resolvePlateMatchupPhase(200);
    assert.equal(start.activeSection, 'QUICK_PLAYER_INFO');
    assert.equal(start.quickInfoOpacity, 1);
    assert.equal(start.winnerOpacity, 0);

    const crossFade = resolvePlateMatchupPhase(
      PLATE_MATCHUP_TIMING.quickInfoHoldMs + PLATE_MATCHUP_TIMING.fadeMs * 0.5,
    );
    assert.ok(crossFade.quickInfoOpacity > 0 && crossFade.quickInfoOpacity < 1);
    assert.ok(crossFade.winnerOpacity > 0 && crossFade.winnerOpacity < 1);

    const winner = resolvePlateMatchupPhase(
      PLATE_MATCHUP_TIMING.quickInfoHoldMs + PLATE_MATCHUP_TIMING.fadeMs + 200,
    );
    assert.equal(winner.activeSection, 'MATCHUP_WINNER');
    assert.equal(winner.quickInfoOpacity, 0);
    assert.equal(winner.winnerOpacity, 1);

    const done = resolvePlateMatchupPhase(
      PLATE_MATCHUP_TIMING.quickInfoHoldMs +
      PLATE_MATCHUP_TIMING.fadeMs * 2 +
      PLATE_MATCHUP_TIMING.winnerHoldMs +
      100,
    );
    assert.equal(done.activeSection, 'HIDDEN');
    assert.equal(done.quickInfoOpacity, 0);
    assert.equal(done.winnerOpacity, 0);
  });

  it('positions the plate matchup overlay above the strike zone with safe top clamp', () => {
    const top = computePlateMatchupTop(300, PLATE_MATCHUP_HEIGHT);
    assert.ok(
      top + PLATE_MATCHUP_HEIGHT < 300,
      `Expected overlay bottom (${top + PLATE_MATCHUP_HEIGHT}) above strikeZoneTop (300)`,
    );
    assert.equal(top, 300 - PLATE_MATCHUP_HEIGHT - 96);
    assert.equal(computePlateMatchupTop(40, PLATE_MATCHUP_HEIGHT), 12);
  });
});
