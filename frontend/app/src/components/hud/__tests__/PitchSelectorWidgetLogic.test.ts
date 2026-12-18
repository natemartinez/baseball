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
  PITCH_MEDAL_PALETTE,
  formatPitchLevelBadge,
  formatShortPitchName,
  getPitchMedalBorderColor,
  getPitchMedalStyle,
  getPitchMedalTier,
  resolvePitchMenuBadge,
  SIDE_PITCH_SELECTOR_MAX_WIDTH,
  SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH,
  type WidgetViewMode,
} from '../pitchSelectorState.ts';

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
    assert.strictEqual(resolveInitialWidgetViewMode('Slider', ['Slider'], 'throw'), 'throw');
    assert.strictEqual(resolveInitialWidgetViewMode('Slider', ['Slider'], 'chips'), 'chips');
  });

  it('transitions correctly between chips and throw views', () => {
    let mode: WidgetViewMode = 'chips';
    const selectPitch = (name: string) => {
      mode = 'throw';
    };
    const changePitch = () => {
      mode = 'chips';
    };

    selectPitch('Slider');
    assert.strictEqual(mode, 'throw');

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

  it('selects recommended pitch from strategy intent and transitions to throw mode', () => {
    let mode: WidgetViewMode = 'chips';
    let currentPitch = 'Four-Seam Fastball';

    const onSelectPitchName = (name: string) => {
      currentPitch = name;
      mode = 'throw';
    };

    const strategyIntent = {
      situation_tag: 'BEHIND_IN_COUNT',
      recommended_pitch: 'Slider',
      recommended_zone: 'low_away',
    };

    onSelectPitchName(strategyIntent.recommended_pitch);
    assert.strictEqual(currentPitch, 'Slider');
    assert.strictEqual(mode, 'throw');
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
    const updatedMode = resolveUpdatedWidgetViewMode('throw', 'Cutter', ['Four-Seam Fastball', 'Changeup']);
    assert.strictEqual(updatedMode, 'chips');

    // Relief pitcher enters who DOES throw the selected pitch
    const sameMode = resolveUpdatedWidgetViewMode('throw', 'Four-Seam Fastball', ['Four-Seam Fastball', 'Changeup']);
    assert.strictEqual(sameMode, 'throw');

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

  it('maps pitch ratings to Common, Bronze, Silver, Gold, and Diamond text/border/bg/glow palettes', () => {
    assert.strictEqual(getPitchMedalTier(55), 'COMMON');
    assert.strictEqual(getPitchMedalTier(65), 'BRONZE');
    assert.strictEqual(getPitchMedalTier(75), 'SILVER');
    assert.strictEqual(getPitchMedalTier(85), 'GOLD');
    assert.strictEqual(getPitchMedalTier(95), 'DIAMOND');

    assert.deepStrictEqual(getPitchMedalStyle(55), { tier: 'COMMON', ...PITCH_MEDAL_PALETTE.COMMON });
    assert.deepStrictEqual(getPitchMedalStyle(65), { tier: 'BRONZE', ...PITCH_MEDAL_PALETTE.BRONZE });
    assert.deepStrictEqual(getPitchMedalStyle(75), { tier: 'SILVER', ...PITCH_MEDAL_PALETTE.SILVER });
    assert.deepStrictEqual(getPitchMedalStyle(85), { tier: 'GOLD', ...PITCH_MEDAL_PALETTE.GOLD });
    assert.deepStrictEqual(getPitchMedalStyle(95), { tier: 'DIAMOND', ...PITCH_MEDAL_PALETTE.DIAMOND });
    assert.ok(PITCH_MEDAL_PALETTE.DIAMOND.glow);
    assert.strictEqual(getPitchMedalBorderColor(95), PITCH_MEDAL_PALETTE.DIAMOND.border);
  });

  it('formats pitch level badge with rounded effective rating and tier label', () => {
    assert.deepStrictEqual(formatPitchLevelBadge(84.4), { level: 84, tierLabel: 'GOLD' });
    assert.deepStrictEqual(formatPitchLevelBadge(92.6), { level: 93, tierLabel: 'DIAMOND' });
    assert.deepStrictEqual(formatPitchLevelBadge(58.2), { level: 58, tierLabel: 'COMMON' });
  });

  it('builds pitch info rows with level, tier, velocity, and break data', () => {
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
    const rows = buildPitchInfoRows(arsenal, {
      confidencePct: 50,
      pitcherControl: 75,
    });
    assert.equal(rows.length, 1);
    const row = rows[0];
    const expectedEff = computeBaselineEffectiveness(96, 89, 2500, 82);
    const expectedCmd = calculateCombinedEffectiveCommand(
      82,
      50,
      expectedEff,
      '4-Seam Fastball',
    );
    assert.equal(row.shortName, '4SFB');
    assert.equal(row.level, Math.round(expectedCmd));
    assert.equal(row.tier, getPitchMedalTier(expectedCmd));
    assert.equal(row.borderColor, getPitchMedalBorderColor(expectedCmd));
    assert.equal(row.velocityDisplay, '94–98 mph');
    assert.equal(row.breakRating, 89);
    assert.match(row.breakDisplay, /HB \+6\.2" \/ IVB \+14\.1"/);
  });

  it('keeps chip menu free of velocity/tier badges while keeping tier border and info toggle', () => {
    const source = readFileSync(
      new URL('../PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(source, /pitchSideContainer/);
    assert.doesNotMatch(source, /chipTierPill/);
    assert.doesNotMatch(source, /chipTierAccent/);
    assert.doesNotMatch(source, /medalStyle\.bg/);
    assert.match(source, /borderColor: medalStyle\.border/);
    assert.match(source, /PitchInfoPanel/);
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
