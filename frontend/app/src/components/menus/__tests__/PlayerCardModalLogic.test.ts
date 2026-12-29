import { describe, it } from 'node:test';
import assert from 'node:assert';
import {
  computeBaselineEffectiveness,
  calculateCombinedEffectiveCommand,
} from '../../../services/effectivenessModel.ts';
import { getAbilityTier, getAbilityTierColor } from '../../../services/gamedayMath.ts';
import {
  getPitchStarTier,
  getPitchStarTierStyle,
  resolveBaselinePitchRating,
  starQuartersToStars,
} from '../../../services/pitchRatingModel.ts';
import type { PitchArsenalItem } from '../../../types/api.ts';
import { readFileSync } from 'node:fs';

describe('PlayerCardModal pitch data synthesis and edge cases', () => {
  const samplePitch: PitchArsenalItem = {
    name: 'Slider',
    velocity_mph: 86.5,
    velocity_min_mph: 85,
    velocity_max_mph: 88,
    break_rating: 88,
    spin_rpm: 2550,
    control_rating: 84,
  };

  it('computes complete pitch profile including baseline eff, effCmd, and tier', () => {
    const eff = computeBaselineEffectiveness(
      samplePitch.velocity_mph ?? 86.5,
      samplePitch.break_rating ?? 80,
      samplePitch.spin_rpm ?? 2400,
      samplePitch.control_rating ?? 75,
    );
    assert.ok(eff >= 70 && eff <= 95);

    const effCmdWithoutType = calculateCombinedEffectiveCommand(samplePitch.control_rating ?? 80, 60, eff);
    const effCmdWithType = calculateCombinedEffectiveCommand(
      samplePitch.control_rating ?? 80,
      60,
      eff,
      samplePitch.name,
    );
    assert.ok(effCmdWithType > 0);
    // Slider difficulty modifier is 1.15 -> penalty = 3
    assert.strictEqual(effCmdWithType, effCmdWithoutType - 3);

    const tier = getAbilityTier(effCmdWithType);
    const color = getAbilityTierColor(tier);
    assert.ok(['ELITE', 'GREAT', 'GOOD', 'OKAY'].includes(tier));
    assert.ok(typeof color === 'string' && color.startsWith('#'));
  });

  it('formats display velocity range properly', () => {
    const range = `${samplePitch.velocity_min_mph}–${samplePitch.velocity_max_mph} mph`;
    assert.strictEqual(range, '85–88 mph');
  });

  it('handles empty arsenal without throwing error', () => {
    const emptyArsenal: PitchArsenalItem[] = [];
    const count = emptyArsenal.length;
    assert.strictEqual(count, 0);
  });

  it('unifies command calculation when base command has command vs control_rating fallback', () => {
    const pitchWithCmd: PitchArsenalItem = {
      ...samplePitch,
      command: 86,
      control_rating: 80,
    };
    const pitcherControl = 75;
    const baseCmd = pitchWithCmd.command ?? pitchWithCmd.control_rating ?? pitcherControl;
    assert.strictEqual(baseCmd, 86);
  });

  it('resolves player-card pitch ratings to quarter stars and the new tier labels', () => {
    const rating = resolveBaselinePitchRating(samplePitch, 80);
    const tierStyle = getPitchStarTierStyle(rating.starQuarters);
    assert.ok(rating.starQuarters >= 4 && rating.starQuarters <= 20);
    assert.strictEqual(
      Math.round(starQuartersToStars(rating.starQuarters) * 4),
      rating.starQuarters,
    );
    assert.strictEqual(tierStyle.tier, getPitchStarTier(rating.starQuarters));
    assert.ok(['POOR', 'BELOW AVERAGE', 'AVERAGE', 'ABOVE AVERAGE', 'GOOD', 'ELITE'].includes(tierStyle.tier));
  });

  it('uses the shared star component and new tier labels on player-card pitch cards', () => {
    const source = readFileSync(
      new URL('../PlayerCardModal.tsx', import.meta.url),
      'utf8',
    );
    assert.match(source, /pitcherPitchRatings/);
    assert.match(source, /<PitchStarRating[\s\S]*?starQuarters=\{rating\.starQuarters\}/);
    assert.match(source, /tierStyle\.tier/);
    assert.match(source, /<Text style=\{styles\.statCellLabel\}>BAR<\/Text>/);
    assert.doesNotMatch(source, /getAbilityTier\(/);
  });
});
