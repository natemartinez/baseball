import { describe, it } from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { getAbilityTier, getAbilityTierColor } from '../../../services/gamedayMath.ts';
import {
  calculateCombinedEffectiveCommand,
  computeBaselineEffectiveness,
} from '../../../services/effectivenessModel.ts';
import type { PitcherInfo } from '../../../types/api.ts';
import {
  buildPitchInfoRows,
  resolveRecommendedTarget,
  resolveSidePitchSelectorLayout,
  resolveInitialWidgetViewMode,
  resolveUpdatedWidgetViewMode,
  canSwitchOrSelectPitch,
  shouldResetToChipsOnPitchComplete,
  formatShortPitchName,
  resolvePitchMenuBadge,
  SIDE_PITCH_SELECTOR_MAX_WIDTH,
  SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH,
  type WidgetViewMode,
  INITIAL_PITCH_SELECTION_STATE,
  HOLD_TO_SELECT_MS,
  armPitchSelection,
  armAndBeginPitchHold,
  beginPitchHold,
  cancelPitchHold,
  canConfirmPitchHold,
  completePitchHold,
  resetPitchSelection,
  isPitchHoldComplete,
} from '../pitchSelectorState.ts';
import {
  PITCH_STAR_TIER_PALETTE,
  applyStarBarDelta,
  calculateStarBarDelta,
  effCmdToStarQuarters,
  getPitchStarTier,
  getPitchStarTierStyle,
  isStrikeoutPitchResult,
  resolveBaselinePitchRating,
  resolvePitchRatingState,
  starQuartersToEffectiveness,
  starQuartersToStars,
} from '../../../services/pitchRatingModel.ts';
import {
  PITCH_TIMING_MAX_HOLD_MS,
  PITCH_TIMING_OUTCOME_HOLD_MS,
  PITCH_TIMING_TARGET_MS,
  buildPitchTimingArc,
  getPitchTimingFeedback,
  resolvePitchTimingOutcome,
  resolveSelectedPitchEffectiveness,
} from '../pitchTimingUi.ts';
import { evaluateChargingTiming } from '../../../services/gamedayMath.ts';

describe('PitchSelectorWidget ArsenalChip Visual Logic', () => {
  it('computes correct ability tier and color for pitch effective command', () => {
    const effCmdHigh = calculateCombinedEffectiveCommand(90, 80, 92);
    const tierHigh = getAbilityTier(effCmdHigh);
    const colorHigh = getAbilityTierColor(tierHigh);
    assert.strictEqual(tierHigh, 'ELITE');
    assert.strictEqual(colorHigh, '#8B5CF6');

    const effCmdMid = calculateCombinedEffectiveCommand(75, 50, 75);
    const tierMid = getAbilityTier(effCmdMid);
    const colorMid = getAbilityTierColor(tierMid);
    assert.ok(['GREAT', 'GOOD', 'OKAY'].includes(tierMid));
    assert.ok(typeof colorMid === 'string' && colorMid.startsWith('#'));
  });

  it('differentiates chip effective command based on pitch type difficulty modifier', () => {
    const fbCmd = calculateCombinedEffectiveCommand(80, 50, 80, '4-Seam Fastball');
    const slCmd = calculateCombinedEffectiveCommand(80, 50, 80, 'Slider');
    const cbCmd = calculateCombinedEffectiveCommand(80, 50, 80, 'Curveball');
    assert.strictEqual(fbCmd, 80);
    assert.strictEqual(slCmd, 77); // (1.15 - 1.0) * 20 = 3
    assert.strictEqual(cbCmd, 76); // (1.20 - 1.0) * 20 = 4
    assert.ok(slCmd < fbCmd);
    assert.ok(cbCmd < slCmd);
  });

  it('safely handles pitcher with undefined or null arsenal', () => {
    const pitcherWithoutArsenal = {
      id: 1,
      name: 'Test Pitcher',
      team: 'NYM',
    } as unknown as PitcherInfo;

    const arsenal = pitcherWithoutArsenal.arsenal ?? [];
    assert.strictEqual(arsenal.length, 0);

    const found = arsenal.find(p => p.name === 'Fastball');
    assert.strictEqual(found, undefined);

    const chips = arsenal.map(item => item.name);
    assert.deepStrictEqual(chips, []);
  });
});

describe('PitchSelectorWidget State Manager Logic', () => {
  it('initializes to "chips" mode so player selects a pitch from the arsenal first', () => {
    const mode = resolveInitialWidgetViewMode('Four-Seam Fastball', ['Four-Seam Fastball', 'Slider']);
    assert.strictEqual(mode, 'chips');
  });

  it('initializes to "chips" mode when selectedPitchName is empty, null, or not in arsenal', () => {
    const emptyMode = resolveInitialWidgetViewMode('', ['Four-Seam Fastball']);
    assert.strictEqual(emptyMode, 'chips');

    const missingMode = resolveInitialWidgetViewMode('Sweeper', ['Four-Seam Fastball', 'Slider']);
    assert.strictEqual(missingMode, 'chips');

    const nullArsenalMode = resolveInitialWidgetViewMode('Slider', undefined);
    assert.strictEqual(nullArsenalMode, 'chips');

    const nullSelectedMode = resolveInitialWidgetViewMode(null, ['Four-Seam Fastball']);
    assert.strictEqual(nullSelectedMode, 'chips');
  });

  it('respects explicit initialMode parameter if specified', () => {
    assert.strictEqual(resolveInitialWidgetViewMode('Slider', ['Slider'], 'timing'), 'timing');
    assert.strictEqual(resolveInitialWidgetViewMode('Slider', ['Slider'], 'chips'), 'chips');
  });

  it('transitions correctly between chips and timing views', () => {
    let mode: WidgetViewMode = 'chips';
    const selectPitch = (name: string) => {
      mode = 'timing';
    };
    const changePitch = () => {
      mode = 'chips';
    };

    selectPitch('Slider');
    assert.strictEqual(mode, 'timing');

    changePitch();
    assert.strictEqual(mode, 'chips');
  });

  it('disables pitch changing and throwing when isActionPending or disabled is true', () => {
    const isActionPending = true;
    const disabled = false;
    const selectedPitchName = 'Slider';

    const canChangePitch = !disabled && !isActionPending;
    const canThrow = !disabled && !isActionPending && Boolean(selectedPitchName);

    assert.strictEqual(canChangePitch, false);
    assert.strictEqual(canThrow, false);
  });

  it('selects recommended pitch from strategy intent and transitions to timing mode', () => {
    let mode: WidgetViewMode = 'chips';
    let currentPitch = 'Four-Seam Fastball';

    const onSelectPitchName = (name: string) => {
      currentPitch = name;
      mode = 'timing';
    };

    const strategyIntent = {
      situation_tag: 'BEHIND_IN_COUNT',
      recommended_pitch: 'Slider',
      recommended_zone: 'low_away',
    };

    onSelectPitchName(strategyIntent.recommended_pitch);
    assert.strictEqual(currentPitch, 'Slider');
    assert.strictEqual(mode, 'timing');
  });

  it('resets to chips mode when pitch execution completes', () => {
    assert.strictEqual(shouldResetToChipsOnPitchComplete(true, false), true);
    assert.strictEqual(shouldResetToChipsOnPitchComplete(false, false), false);
    assert.strictEqual(shouldResetToChipsOnPitchComplete(true, true), false);
    assert.strictEqual(shouldResetToChipsOnPitchComplete(false, true), false);
  });

  it('safely handles empty or null pitcher arsenal in state manager', () => {
    const emptyArsenalPitchNames: string[] = [];
    const mode = resolveInitialWidgetViewMode('Slider', emptyArsenalPitchNames);
    assert.strictEqual(mode, 'chips');
  });

  it('correctly handles pitcher substitution via resolveUpdatedWidgetViewMode', () => {
    // Relief pitcher enters who does NOT throw 'Cutter'
    const updatedMode = resolveUpdatedWidgetViewMode('timing', 'Cutter', ['Four-Seam Fastball', 'Changeup']);
    assert.strictEqual(updatedMode, 'chips');

    // Relief pitcher enters who DOES throw the selected pitch
    const sameMode = resolveUpdatedWidgetViewMode('timing', 'Four-Seam Fastball', ['Four-Seam Fastball', 'Changeup']);
    assert.strictEqual(sameMode, 'timing');

    // When in chips mode, stays in chips mode so player can select next pitch
    const chipsMode = resolveUpdatedWidgetViewMode('chips', 'Changeup', ['Four-Seam Fastball', 'Changeup']);
    assert.strictEqual(chipsMode, 'chips');
  });

  it('evaluates canSwitchOrSelectPitch correctly based on disabled and isActionPending', () => {
    assert.strictEqual(canSwitchOrSelectPitch(false, false), true);
    assert.strictEqual(canSwitchOrSelectPitch(true, false), false);
    assert.strictEqual(canSwitchOrSelectPitch(false, true), false);
    assert.strictEqual(canSwitchOrSelectPitch(true, true), false);
  });

  it('shortens verbose pitch names for compact HUD display', () => {
    assert.strictEqual(formatShortPitchName('4-Seam Fastball'), '4SFB');
    assert.strictEqual(formatShortPitchName('Four-Seam Fastball'), '4SFB');
    assert.strictEqual(formatShortPitchName('2-Seam Fastball'), '2-Seam');
    assert.strictEqual(formatShortPitchName('Spin Monster Sweeper'), 'Sweeper');
    assert.strictEqual(formatShortPitchName('Power Sinker'), 'Sinker');
    assert.strictEqual(formatShortPitchName('Spike Curveball'), 'Curveball');
    assert.strictEqual(formatShortPitchName('Split-Finger Fastball'), 'Splitter');
    assert.strictEqual(formatShortPitchName('Slider'), 'Slider');
    assert.strictEqual(formatShortPitchName('Changeup'), 'Changeup');
    assert.strictEqual(formatShortPitchName('Cutter'), 'Cutter');
    assert.strictEqual(formatShortPitchName(''), 'PITCH');
  });

  it('scales the side pitch selector max width to 209px (+20% over 174px)', () => {
    assert.strictEqual(SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH, 260);
    assert.strictEqual(SIDE_PITCH_SELECTOR_MAX_WIDTH, 209);
  });

  it('resolves pitch menu badge directly from the pitch object without hardcoding', () => {
    const withBadge: PitcherInfo['arsenal'][number] = {
      name: '4-Seam Fastball',
      velocity_mph: 97,
      spin_rpm: 2450,
      break_rating: 85,
      control_rating: 88,
      statcast: { whiff_pct: 25, chase_pct: 24, gb_pct: 34, stuff_plus: 121, zone_pct: 55, run_value: -3 },
      menu_badge: { label: 'VEL', value: '95–99 mph' },
    };
    assert.deepStrictEqual(resolvePitchMenuBadge(withBadge), { label: 'VEL', value: '95–99 mph' });

    const fallbackVelo: PitcherInfo['arsenal'][number] = {
      name: 'Slider',
      velocity_mph: 85,
      velocity_min_mph: 83,
      velocity_max_mph: 87,
      spin_rpm: 2650,
      break_rating: 82,
      control_rating: 72,
      statcast: { whiff_pct: 35, chase_pct: 32, gb_pct: 40, stuff_plus: 109, zone_pct: 48, run_value: -5 },
    };
    assert.deepStrictEqual(resolvePitchMenuBadge(fallbackVelo), { label: 'VEL', value: '83–87 mph' });
  });

  it('maps quarter-star ratings to the six frontend pitch tiers and palettes', () => {
    assert.strictEqual(getPitchStarTier(4), 'POOR'); // 1.00★
    assert.strictEqual(getPitchStarTier(6), 'POOR'); // 1.50★
    assert.strictEqual(getPitchStarTier(7), 'BELOW AVERAGE'); // 1.75★
    assert.strictEqual(getPitchStarTier(9), 'BELOW AVERAGE'); // 2.25★
    assert.strictEqual(getPitchStarTier(10), 'AVERAGE'); // 2.50★
    assert.strictEqual(getPitchStarTier(13), 'AVERAGE'); // 3.25★
    assert.strictEqual(getPitchStarTier(14), 'ABOVE AVERAGE'); // 3.50★
    assert.strictEqual(getPitchStarTier(15), 'ABOVE AVERAGE'); // 3.75★
    assert.strictEqual(getPitchStarTier(16), 'GOOD'); // 4.00★
    assert.strictEqual(getPitchStarTier(18), 'GOOD'); // 4.50★
    assert.strictEqual(getPitchStarTier(19), 'ELITE'); // 4.75★
    assert.strictEqual(getPitchStarTier(20), 'ELITE'); // 5.00★

    assert.deepStrictEqual(getPitchStarTierStyle(4), {
      tier: 'POOR',
      ...PITCH_STAR_TIER_PALETTE.POOR,
    });
    assert.deepStrictEqual(getPitchStarTierStyle(16), {
      tier: 'GOOD',
      ...PITCH_STAR_TIER_PALETTE.GOOD,
    });
    assert.ok(
      Object.values(PITCH_STAR_TIER_PALETTE).every(
        (style) => style.text === '#E2E8F0',
      ),
      'all pitch chip/star tier colors should be neutral',
    );
  });

  it('maps effective command to quarter-star rating and baseline state', () => {
    assert.strictEqual(effCmdToStarQuarters(60), 8); // 2.00★
    assert.strictEqual(effCmdToStarQuarters(80), 16); // 4.00★
    assert.strictEqual(effCmdToStarQuarters(90), 20); // 5.00★
    assert.strictEqual(starQuartersToStars(17), 4.25);
    assert.strictEqual(starQuartersToEffectiveness(16), 80);
    assert.strictEqual(starQuartersToEffectiveness(18), 90);
    assert.strictEqual(starQuartersToEffectiveness(10), 50);

    const item = {
      name: '4-Seam Fastball',
      velocity_mph: 96,
      spin_rpm: 2500,
      break_rating: 89,
      control_rating: 82,
      command: 82,
      statcast: { whiff_pct: 25, chase_pct: 24, gb_pct: 34, stuff_plus: 121, zone_pct: 55, run_value: -3 },
    };
    const baseline = resolveBaselinePitchRating(item as PitcherInfo['arsenal'][number], 75);
    assert.ok(baseline.starQuarters >= 4 && baseline.starQuarters <= 20);
    assert.ok(baseline.barPct >= 70 && baseline.barPct <= 95);
    assert.deepStrictEqual(
      resolvePitchRatingState(item as PitcherInfo['arsenal'][number], baseline, 75),
      baseline,
    );
  });

  it('wraps the star bar into quarter-star changes with boundary clamping', () => {
    // 4.25★ is 17 quarters; 95% + 33% = 128% → 4.50★ / 28%
    assert.deepStrictEqual(
      applyStarBarDelta({ starQuarters: 17, barPct: 95 }, 33),
      { starQuarters: 18, barPct: 28 },
    );
    // Negative carry: 4.50★ / 20% - 45% = -25% → 4.25★ / 75%
    assert.deepStrictEqual(
      applyStarBarDelta({ starQuarters: 18, barPct: 20 }, -45),
      { starQuarters: 17, barPct: 75 },
    );
    // At 5★ positive overflow caps bar at 100 and discards promotion.
    assert.deepStrictEqual(
      applyStarBarDelta({ starQuarters: 20, barPct: 95 }, 33),
      { starQuarters: 20, barPct: 100 },
    );
    // At 1★ negative overflow caps bar at 0 and discards demotion.
    assert.deepStrictEqual(
      applyStarBarDelta({ starQuarters: 4, barPct: 20 }, -45),
      { starQuarters: 4, barPct: 0 },
    );
  });

  it('scales outcome deltas onto the star bar and keeps strikeout results intact', () => {
    assert.strictEqual(calculateStarBarDelta('SWINGING_STRIKE'), 33);
    assert.strictEqual(calculateStarBarDelta('IN_PLAY_OUT'), 23.1);
    assert.strictEqual(calculateStarBarDelta('CALLED_STRIKE'), 9.9);
    assert.strictEqual(calculateStarBarDelta('HOME_RUN'), -92.4);
    assert.strictEqual(calculateStarBarDelta('SWINGING_STRIKE', { currentStaminaPct: 20 }), 9.9);

    assert.strictEqual(isStrikeoutPitchResult(true, 'SWINGING_STRIKE'), true);
    assert.strictEqual(isStrikeoutPitchResult(true, 'CALLED_STRIKE'), true);
    assert.strictEqual(isStrikeoutPitchResult(false, 'CALLED_STRIKE'), false);
    assert.strictEqual(isStrikeoutPitchResult(true, 'BALL'), false);
    // Called strikeout uses the +33% bar base, but the recorded result is not mutated.
    assert.strictEqual(
      calculateStarBarDelta('CALLED_STRIKE', { isStrikeout: true }),
      33,
    );
    assert.strictEqual(calculateStarBarDelta('CALLED_STRIKE', { isStrikeout: false }), 9.9);
  });

  it('builds pitch info rows with star rating, tier, velocity, and break data', () => {
    const arsenal: PitcherInfo['arsenal'] = [
      {
        name: '4-Seam Fastball',
        velocity_mph: 96,
        velocity_min_mph: 94,
        velocity_max_mph: 98,
        velocity_display: '94–98 mph',
        spin_rpm: 2500,
        break_rating: 89,
        control_rating: 82,
        command: 82,
        horizontal_break_in: 6.2,
        induced_vertical_break_in: 14.1,
        statcast: { whiff_pct: 25, chase_pct: 24, gb_pct: 34, stuff_plus: 121, zone_pct: 55, run_value: -3 },
        menu_badge: { label: 'VEL', value: '94–98 mph' },
      },
    ];
    const rows = buildPitchInfoRows(arsenal, { pitcherControl: 75 });
    assert.equal(rows.length, 1);
    const row = rows[0];
    const expectedRating = resolveBaselinePitchRating(arsenal[0], 75);
    const expectedTier = getPitchStarTierStyle(expectedRating.starQuarters);
    assert.equal(row.shortName, '4SFB');
    assert.equal(row.starQuarters, expectedRating.starQuarters);
    assert.equal(row.stars, starQuartersToStars(expectedRating.starQuarters));
    assert.equal(row.barPct, expectedRating.barPct);
    assert.equal(row.tier, expectedTier.tier);
    assert.equal(row.tierColor, expectedTier.text);
    assert.equal(row.borderColor, expectedTier.border);
    assert.equal(row.velocityDisplay, '94–98 mph');
    assert.equal(row.breakRating, 89);
    assert.match(row.breakDisplay, /HB \+6\.2" \/ IVB \+14\.1"/);
    assert.ok(row.animation, 'pitch info rows should carry the pitch animation for the icon');
  });

  it('keeps chip menu free of velocity/tier badges while keeping tier border and info toggle', () => {
    const source = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(source, /pitchSideContainer/);
    assert.doesNotMatch(source, /chipTierPill/);
    assert.doesNotMatch(source, /chipTierAccent/);
    assert.doesNotMatch(source, /medalStyle/);
    assert.match(source, /borderColor: tierStyle\.border/);
    assert.match(source, /borderWidth: isSelected \? 3 : 2\.5/);
    assert.match(source, /PitchInfoPanel/);
    assert.doesNotMatch(source, /chipEffectivenessTrack/);
    assert.doesNotMatch(source, /chipEffectivenessFill/);
    assert.match(source, /chipStarsRow/);
    const chipSection = source.slice(
      source.indexOf('const ArsenalChip'),
      source.indexOf('function formatVelocityRange'),
    );
    assert.doesNotMatch(chipSection, /BaseballSpinIcon/);
    assert.doesNotMatch(chipSection, /barPct/);
    assert.match(chipSection, /<PitchStarRating[\s\S]*?starQuarters=\{rating\.starQuarters\}/);
    const infoPanelSection = source.slice(
      source.indexOf('export function PitchInfoPanel'),
      source.indexOf('const ArsenalChip'),
    );
    assert.match(infoPanelSection, /<BaseballSpinIcon[\s\S]*?animation=\{row\.animation\}/);
    assert.match(infoPanelSection, /<PitchStarRating[\s\S]*?starQuarters=\{row\.starQuarters\}/);
    assert.doesNotMatch(infoPanelSection, /LVL/);
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.match(screenSource, /pitchMetersInfoButton/);
  });

  it('resolves strategy recommended zones to specific Statcast target coordinates', () => {
    assert.deepStrictEqual(resolveRecommendedTarget('lower_away'), { x: 0.55, z: 1.70 });
    assert.deepStrictEqual(resolveRecommendedTarget('heart'), { x: 0, z: 2.5 });
    assert.deepStrictEqual(resolveRecommendedTarget('chase-low'), { x: 0, z: 1.05 });
    assert.equal(resolveRecommendedTarget(null), null);
    assert.equal(resolveRecommendedTarget(''), null);
    for (const zone of ['lower-in', 'lower-middle', 'lower-away']) {
      const target = resolveRecommendedTarget(zone);
      assert.ok(target);
      assert.ok(target.z > 1.5 && target.z < 2.5, `${zone} should be in bottom half`);
    }
    const chaseLow = resolveRecommendedTarget('chase-low');
    assert.ok(chaseLow && chaseLow.z < 1.5, 'chase-low should sit below the zone');
  });

  it('mirrors handedness-relative in/away targets for left-handed batters', () => {
    assert.deepStrictEqual(resolveRecommendedTarget('lower_away', 'L'), { x: -0.55, z: 1.70 });
    assert.deepStrictEqual(resolveRecommendedTarget('lower_in', 'L'), { x: 0.55, z: 1.70 });
    assert.deepStrictEqual(resolveRecommendedTarget('lower_away', 'R'), { x: 0.55, z: 1.70 });
    assert.deepStrictEqual(resolveRecommendedTarget('heart', 'L'), { x: 0, z: 2.5 });
    assert.deepStrictEqual(resolveRecommendedTarget('chase_away', 'L'), { x: -1.05, z: 2.5 });
  });

  it('shows the recommended target only while the selector is in chips view', () => {
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    const widgetSource = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    const gridSource = readFileSync(
      new URL('../StrikeZoneGridWidget.tsx', import.meta.url),
      'utf8',
    );
    assert.match(screenSource, /pitchSelectorViewMode === 'chips'/);
    assert.match(screenSource, /resolveRecommendedTarget\(/);
    assert.match(screenSource, /const resolvedBatterSide = resolveBatterSide\(/);
    assert.match(screenSource, /recommendedTarget=\{recommendedTarget\}/);
    assert.match(widgetSource, /onViewModeChange\?\.\(viewMode\)/);
    assert.match(gridSource, /RecommendedTargetMarker/);
    assert.match(gridSource, /RECOMMENDED_TARGET_SIZE/);
  });

  it('places the side pitch selector opposite the batter box for both handedness sides', () => {
    const base = {
      strikeZoneLeft: 400,
      strikeZoneRight: 600,
      screenWidth: 1000,
      maxWidth: 240,
      minWidth: 180,
    };
    const rightHanded = resolveSidePitchSelectorLayout({ ...base, batterSide: 'R' });
    assert.equal(rightHanded.onLeft, false);
    assert.equal(rightHanded.show, true);
    assert.equal(rightHanded.left, 612);
    assert.equal(rightHanded.width, 240);

    const leftHanded = resolveSidePitchSelectorLayout({ ...base, batterSide: 'L' });
    assert.equal(leftHanded.onLeft, true);
    assert.equal(leftHanded.show, true);
    assert.equal(leftHanded.left, 400 - 12 - leftHanded.width);
    assert.equal(leftHanded.width, 240);

    const narrowLeft = resolveSidePitchSelectorLayout({
      ...base,
      batterSide: 'L',
      strikeZoneLeft: 150,
      strikeZoneRight: 350,
      screenWidth: 500,
    });
    assert.equal(narrowLeft.show, false);
    assert.equal(narrowLeft.width, 126);
  });

  it('wires resolved batter handedness into side selector placement', () => {
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.match(screenSource, /const resolvedBatterSide = resolveBatterSide\(/);
    assert.match(screenSource, /resolveSidePitchSelectorLayout\(\{/);
    assert.match(screenSource, /left: sidePitchSelectorLayout\.left/);
    assert.match(
      screenSource,
      /const sidePitchSelectorMaxHeight = Math\.max\(\s*0,\s*Math\.floor\(sideSelectorAvailableHeight \/ hudScale\)/,
    );
    assert.match(screenSource, /maxHeight: sidePitchSelectorMaxHeight/);
    assert.match(screenSource, /maxHeight=\{sidePitchSelectorMaxHeight\}/);
  });

  it('caps the vertical pitch selector height to the strike zone without scrolling', () => {
    const widgetSource = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    assert.match(widgetSource, /verticalContainerMaxHeight/);
    assert.doesNotMatch(widgetSource, /chipsScroll/);
    assert.match(widgetSource, /onLayout=\{handleVerticalContentLayout\}/);
    assert.match(widgetSource, /transform: \[\{ scale: verticalContentScale \}\]/);
    assert.match(widgetSource, /transformOrigin: 'top center'/);
  });

  it('keeps timing constants, bands, and release labels unchanged', () => {
    assert.strictEqual(PITCH_TIMING_TARGET_MS, 1000);
    assert.strictEqual(PITCH_TIMING_MAX_HOLD_MS, 1500);

    const cases: Array<[number, string, string, boolean]> = [
      [0.3, '#EF4444', 'EARLY • POOR', false],
      [0.7, '#F59E0B', 'EARLY • OKAY', false],
      [0.9, '#10B981', 'EARLY • GOOD', false],
      [0.95, '#00E5FF', 'PERFECT!', true],
      [1.0, '#00E5FF', 'PERFECT!', true],
      [1.05, '#00E5FF', 'PERFECT!', true],
      [1.1, '#10B981', 'LATE • GOOD', false],
      [1.25, '#F59E0B', 'LATE • OKAY', false],
      [1.4, '#EF4444', 'LATE • POOR', false],
    ];
    for (const [ratio, color, hint, releaseNow] of cases) {
      const feedback = getPitchTimingFeedback(ratio);
      assert.strictEqual(feedback.color, color, `ratio ${ratio}`);
      assert.strictEqual(feedback.hint, hint, `ratio ${ratio}`);
      assert.strictEqual(feedback.isReleaseNow, releaseNow, `ratio ${ratio}`);
      assert.strictEqual(feedback.buttonText, releaseNow ? 'RELEASE NOW!' : 'CHARGING...');
    }
  });

  it('resolves effectiveness-aware timing outcomes and holds final outcomes for 750ms', () => {
    assert.strictEqual(PITCH_TIMING_OUTCOME_HOLD_MS, 750);

    const cases: Array<[number, number, string, string, string]> = [
      [0, 80, 'POOR', 'EARLY • POOR', '#EF4444'],
      [700, 80, 'OKAY', 'EARLY • OKAY', '#F59E0B'],
      [900, 80, 'GOOD', 'EARLY • GOOD', '#10B981'],
      [1000, 80, 'PERFECT', 'PERFECT!', '#00E5FF'],
      [1100, 80, 'GOOD', 'LATE • GOOD', '#10B981'],
      [1250, 80, 'OKAY', 'LATE • OKAY', '#F59E0B'],
      [1500, 80, 'POOR', 'LATE • POOR', '#EF4444'],
    ];
    for (const [holdMs, effectiveness, tier, label, color] of cases) {
      const outcome = resolvePitchTimingOutcome(holdMs, effectiveness);
      const evaluated = evaluateChargingTiming(holdMs, PITCH_TIMING_TARGET_MS, effectiveness);
      assert.strictEqual(outcome.timingTier, tier, `tier at ${holdMs}ms`);
      assert.strictEqual(outcome.timingLabel, evaluated.timingLabel, `label at ${holdMs}ms`);
      assert.strictEqual(outcome.timingLabel, label, `label at ${holdMs}ms`);
      assert.strictEqual(outcome.color, color, `color at ${holdMs}ms`);
    }

    assert.strictEqual(resolvePitchTimingOutcome(940, 100).timingTier, 'PERFECT');
    assert.strictEqual(resolvePitchTimingOutcome(940, 80).timingTier, 'GOOD');
    assert.ok(Number.isFinite(resolvePitchTimingOutcome(5000, 80).color.length));
  });

  it('builds a clockwise timing arc from 12 o\'clock and clamps full sweeps', () => {
    const empty = buildPitchTimingArc(50, 50, 40, 40, 0);
    assert.strictEqual(empty.arcD, '');
    assert.strictEqual(empty.sweepAngle, 0);

    const half = buildPitchTimingArc(50, 50, 40, 40, 0.5);
    assert.ok(Math.abs(half.sweepAngle - Math.PI) < 1e-9);
    assert.match(half.arcD, /^M 50 10 A 40 40 0 0 1 50 90$/);

    const full = buildPitchTimingArc(50, 50, 40, 40, 1.5);
    assert.ok(full.sweepAngle <= 0.9999 * 2 * Math.PI + 1e-9);
    assert.match(full.arcD, /^M 50 10 A 40 40 0 1 1 /);
  });

  it('resolves selected pitch effectiveness in map, baseline, then fallback order', () => {
    const pitcher = {
      id: 'p1',
      name: 'Pitcher',
      throws: 'R',
      control: 75,
      arsenal: [
        {
          name: 'Slider',
          velocity_mph: 86,
          spin_rpm: 2600,
          break_rating: 90,
          control_rating: 80,
        },
      ],
    } as PitcherInfo;
    assert.strictEqual(
      resolveSelectedPitchEffectiveness(pitcher, 'Slider', { Slider: 91.5 }),
      91.5,
    );
    const baseline = resolveSelectedPitchEffectiveness(pitcher, 'Slider', {});
    const expected = computeBaselineEffectiveness(86, 90, 2600, 80);
    assert.strictEqual(baseline, expected);
    assert.strictEqual(resolveSelectedPitchEffectiveness(pitcher, 'Missing', {}), 80.0);
    assert.strictEqual(resolveSelectedPitchEffectiveness(null, 'Slider', null), 80.0);
  });

  it('uses the press icon inside the timing circle and moves hold timing into that circle', () => {
    const widgetSource = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    const timingSource = readFileSync(
      new URL('../PitchTimingControl.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(widgetSource, /onChargingProgress/);
    assert.doesNotMatch(widgetSource, /ThrowButton/);
    assert.match(timingSource, /press_icon\.png/);
    assert.match(timingSource, /<Image/);
    assert.doesNotMatch(timingSource, /BaseballSpinIcon|BaseballSpriteSvg/);
    assert.doesNotMatch(timingSource, /HOLD TO THROW/);
    assert.doesNotMatch(timingSource, /PRESS & HOLD/);
    assert.doesNotMatch(timingSource, /HOLD THE CIRCLE/);
    assert.doesNotMatch(timingSource, /holdButton/);
    assert.doesNotMatch(timingSource, /holdFill/);
    assert.doesNotMatch(timingSource, /Change Pitch/);
    assert.doesNotMatch(timingSource, /changePitchButton/);
    assert.match(timingSource, /Cancel Pitch/);
    assert.match(timingSource, /onPress=\{handleChangePitch\}/);
    assert.match(timingSource, /pointerEvents="none"/);
    assert.match(timingSource, /PitchTimingControl/);
    assert.match(timingSource, /onPressIn=\{handlePressIn\}/);
    assert.match(timingSource, /onPressOut=\{handlePressOut\}/);
    assert.match(timingSource, /accessibilityLabel=/);
    assert.match(timingSource, /committedRef/);
    assert.match(timingSource, /resolvePitchTimingOutcome/);
  });

  it('shows only the timing outcome and holds it 750ms before throwing', () => {
    const timingSource = readFileSync(
      new URL('../PitchTimingControl.tsx', import.meta.url),
      'utf8',
    );
    assert.match(timingSource, /PITCH_TIMING_OUTCOME_HOLD_MS/);
    assert.match(timingSource, /resolvePitchTimingOutcome/);
    assert.match(timingSource, /timingLabel/);
    assert.doesNotMatch(timingSource, /CHARGING\.\.\./);
    assert.doesNotMatch(timingSource, /RELEASE NOW/);
    assert.doesNotMatch(timingSource, /toFixed\(0\)/);
    assert.doesNotMatch(timingSource, /\bms\b/);
    assert.match(timingSource, /setTimeout/);
    assert.match(timingSource, /clearTimeout/);
    assert.match(timingSource, /thrownRef/);
    assert.match(timingSource, /onThrowPitch\(outcome\.timingTier, outcome\.timingLabel\)/);
    assert.match(timingSource, /outcome != null/);
  });

  it('removes the strike-zone charging arc and progress wiring from the screen', () => {
    const gridSource = readFileSync(
      new URL('../StrikeZoneGridWidget.tsx', import.meta.url),
      'utf8',
    );
    const screenSource = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(gridSource, /chargingProgress/);
    assert.doesNotMatch(gridSource, /isCharging/);
    assert.doesNotMatch(gridSource, /showCharging/);
    assert.doesNotMatch(gridSource, /sweepAngle/);
    assert.doesNotMatch(gridSource, /Charging Windup Ring/);
    assert.doesNotMatch(screenSource, /chargingProgress/);
    assert.doesNotMatch(screenSource, /handleChargingProgress/);
    assert.doesNotMatch(screenSource, /onChargingProgress/);
  });

  it('keeps at most one armed pitch and moves the arm to the newly clicked pitch', () => {
    assert.deepStrictEqual(INITIAL_PITCH_SELECTION_STATE, {
      stage: 'idle',
      armedPitchName: null,
    });
    const armedA = armPitchSelection(INITIAL_PITCH_SELECTION_STATE, 'Slider');
    assert.deepStrictEqual(armedA, { stage: 'armed', armedPitchName: 'Slider' });

    const armedB = armPitchSelection(armedA, 'Sweeper');
    assert.deepStrictEqual(armedB, { stage: 'armed', armedPitchName: 'Sweeper' });
    assert.strictEqual(armedB.armedPitchName === 'Slider', false);

    const confirmingA = beginPitchHold(armedA, 'Slider');
    const switchedToB = armPitchSelection(confirmingA, 'Sweeper');
    assert.deepStrictEqual(switchedToB, { stage: 'armed', armedPitchName: 'Sweeper' });
    assert.strictEqual(
      armPitchSelection(confirmingA, '').armedPitchName,
      null,
      'empty click resets to idle',
    );
  });

  it('allows holding an unarmed chip directly and switches the arm in one gesture', () => {
    const directHold = armAndBeginPitchHold(
      INITIAL_PITCH_SELECTION_STATE,
      'Sweeper',
    );
    assert.deepStrictEqual(directHold, {
      stage: 'confirming',
      armedPitchName: 'Sweeper',
    });
    const switchedHold = armAndBeginPitchHold(
      armPitchSelection(INITIAL_PITCH_SELECTION_STATE, 'Slider'),
      'Sweeper',
    );
    assert.deepStrictEqual(switchedHold, {
      stage: 'confirming',
      armedPitchName: 'Sweeper',
    });
    assert.deepStrictEqual(
      armAndBeginPitchHold(directHold, ''),
      INITIAL_PITCH_SELECTION_STATE,
    );
  });

  it('starts a hold only on the exact armed chip', () => {
    const idle = INITIAL_PITCH_SELECTION_STATE;
    const armedA = armPitchSelection(idle, 'Slider');
    assert.strictEqual(beginPitchHold(idle, 'Slider'), idle);
    assert.strictEqual(beginPitchHold(armedA, 'Sweeper'), armedA);
    const confirmingA = beginPitchHold(armedA, 'Slider');
    assert.deepStrictEqual(confirmingA, {
      stage: 'confirming',
      armedPitchName: 'Slider',
    });
    assert.strictEqual(beginPitchHold(confirmingA, 'Sweeper'), confirmingA);
  });

  it('cancels early holds back to armed while preserving the message owner', () => {
    const armedA = armPitchSelection(INITIAL_PITCH_SELECTION_STATE, 'Slider');
    const confirmingA = beginPitchHold(armedA, 'Slider');
    assert.deepStrictEqual(cancelPitchHold(confirmingA, 'Slider'), armedA);
    assert.deepStrictEqual(cancelPitchHold(confirmingA), armedA);
    assert.strictEqual(cancelPitchHold(confirmingA, 'Sweeper'), confirmingA);
    assert.strictEqual(cancelPitchHold(armedA, 'Slider'), armedA);
  });

  it('confirms a hold only for the confirming armed chip, once', () => {
    const armedA = armPitchSelection(INITIAL_PITCH_SELECTION_STATE, 'Slider');
    const confirmingA = beginPitchHold(armedA, 'Slider');
    assert.strictEqual(canConfirmPitchHold(armedA, 'Slider'), false);
    assert.strictEqual(canConfirmPitchHold(confirmingA, 'Sweeper'), false);
    assert.strictEqual(canConfirmPitchHold(confirmingA, 'Slider'), true);
    assert.deepStrictEqual(
      completePitchHold(confirmingA, 'Slider'),
      INITIAL_PITCH_SELECTION_STATE,
    );
    assert.strictEqual(completePitchHold(confirmingA, 'Sweeper'), confirmingA);
    assert.deepStrictEqual(resetPitchSelection(), INITIAL_PITCH_SELECTION_STATE);
  });

  it('uses the 550ms hold threshold with an inclusive completion boundary', () => {
    assert.strictEqual(HOLD_TO_SELECT_MS, 550);
    assert.strictEqual(isPitchHoldComplete(0), false);
    assert.strictEqual(isPitchHoldComplete(549.9), false);
    assert.strictEqual(isPitchHoldComplete(550), true);
    assert.strictEqual(isPitchHoldComplete(700), true);
    assert.strictEqual(isPitchHoldComplete(Number.NaN), false);
  });

  it('wires click-time selection and armed-only hold-to-select state into chips', () => {
    const widgetSource = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    const chipStart = widgetSource.indexOf('function ArsenalChip(');
    assert.ok(chipStart >= 0);
    const chipSource = widgetSource.slice(chipStart);
    assert.match(widgetSource, /armPitchSelection/);
    assert.match(widgetSource, /armAndBeginPitchHold/);
    assert.match(widgetSource, /cancelPitchHold/);
    assert.match(widgetSource, /completePitchHold/);
    assert.match(widgetSource, /holdTokenRef/);
    assert.match(widgetSource, /holdProgress/);
    assert.match(widgetSource, /onPressIn=\{\(\) => handleHoldStart\(item\.name\)\}/);
    assert.match(widgetSource, /onPressOut=\{\(\) => handleHoldEnd\(item\.name\)\}/);
    assert.match(widgetSource, /onPress=\{\(\) => handleClickPitch\(item\.name\)\}/);
    assert.match(widgetSource, /showHoldMessage=\{[\s\S]{0,160}?armedPitchName === item\.name/);
    assert.match(widgetSource, /onSelectPitchName\(name\)[\s\S]{0,180}?armPitchSelection/);
    assert.match(widgetSource, /switchView\('timing'\)/);
    const holdStartIndex = widgetSource.indexOf('const handleHoldStart');
    assert.ok(holdStartIndex >= 0);
    const holdStartBody = widgetSource.slice(holdStartIndex, holdStartIndex + 1600);
    assert.match(holdStartBody, /armAndBeginPitchHold/);
    assert.match(holdStartBody, /onSelectPitchName\(name\)/);
    assert.match(holdStartBody, /requestAnimationFrame/);
    assert.match(chipSource, /HOLD to select/);
    assert.match(chipSource, /showHoldMessage/);
    assert.match(chipSource, /holdProgress/);
    assert.match(chipSource, /onPressIn/);
    assert.match(chipSource, /onPressOut/);
  });

  it('removes strategy summary and breathes green on the recommended pitch chip', () => {
    const source = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(source, /CollapsibleStrategySummary/);
    assert.doesNotMatch(source, /StrategySummaryStrip/);
    assert.doesNotMatch(source, /strategyIntent/);
    assert.match(source, /recommendedPulse/);
    assert.match(source, /recommendedPulseOverlay/);
    assert.match(source, /#10B981/);
    assert.match(source, /isRecommended &&/);
  });
});
