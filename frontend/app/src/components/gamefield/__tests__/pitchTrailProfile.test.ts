import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_PITCH_TRAIL_LOOK,
  breakPowerForFamily,
  buildPitchTrailProfile,
  buildPitchTrailSegments,
  classifyPitchFamily,
  resolvePitchTrailLook,
  samplePitchTrailMarkers,
  type PitchTrailFamily,
  type PitchTrailPreviewInput,
} from '../pitchTrailProfile';
import { movementForPitch } from '../../../services/pitchTrajectory';
import type { PitchArsenalItem } from '../../../types/api';

const basePitch = (overrides: Partial<PitchArsenalItem>): PitchArsenalItem => ({
  name: '4-Seam Fastball',
  category: 'FASTBALL',
  velocity_mph: 95,
  spin_rpm: 2400,
  break_rating: 85,
  control_rating: 80,
  horizontal_break_in: -7.5,
  induced_vertical_break_in: 16,
  statcast: {
    whiff_pct: 24,
    chase_pct: 24,
    gb_pct: 34,
    stuff_plus: 115,
    zone_pct: 52,
    run_value: -4,
  },
  ...overrides,
});

const release: [number, number, number] = [-2.1, 5.9, -54.5];

function makeInput(
  pitch: PitchArsenalItem,
  overrides: Partial<PitchTrailPreviewInput> = {},
): PitchTrailPreviewInput {
  return {
    pitch,
    pitcherHand: 'R',
    release,
    target: { x: 0, z: 2.5 },
    effectiveness: 80,
    ...overrides,
  };
}

describe('Pitch trail telemetry profile', () => {
  it('maps pitch telemetry to distinct trail families and styles', () => {
    const cases: Array<[string, Partial<PitchArsenalItem>, string]> = [
      ['four-seam', { name: '4-Seam Fastball', horizontal_break_in: -7.5, induced_vertical_break_in: 16 }, 'FOUR_SEAM'],
      ['sinker', { name: 'Power Sinker', horizontal_break_in: -14, induced_vertical_break_in: 6 }, 'SINKER'],
      ['cutter', { name: 'Cutter', horizontal_break_in: 4, induced_vertical_break_in: 6 }, 'CUTTER'],
      ['slider', { name: 'Slider', horizontal_break_in: 5.5, induced_vertical_break_in: -1 }, 'SLIDER'],
      ['sweeper', { name: 'Spin Monster Sweeper', horizontal_break_in: 18.2, induced_vertical_break_in: 4.5 }, 'SWEEPER'],
      ['curve', { name: 'Spike Curveball', horizontal_break_in: -8, induced_vertical_break_in: -12 }, 'CURVE'],
      ['knuckle curve', { name: 'Knuckle Curve', horizontal_break_in: -8, induced_vertical_break_in: -12 }, 'KNUCKLE_CURVE'],
      ['changeup', { name: 'Circle Changeup', horizontal_break_in: -12, induced_vertical_break_in: 2 }, 'CHANGEUP'],
      ['splitter', { name: 'Split-Finger Fastball', horizontal_break_in: -6, induced_vertical_break_in: -2 }, 'SPLITTER'],
    ];

    const profiles = cases.map(([label, overrides, expectedFamily]) => {
      const profile = buildPitchTrailProfile(makeInput(basePitch(overrides)));
      assert.equal(profile.family, expectedFamily, label);
      assert.equal(profile.samples.length, 40);
      assert.ok(profile.samples[0].x <= 2.2);
      assert.ok(profile.samples.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y) && Number.isFinite(p.z)));
      return profile;
    });

    const colors = new Set(profiles.map((p) => p.style.primaryColor));
    assert.ok(colors.size >= 8, 'families should have distinct primary colors');
    const patterns = new Set(profiles.map((p) => p.style.linePattern));
    assert.ok(patterns.size >= 3, 'families should vary line pattern');
  });

  it('uses the shared high-contrast palette for the marquee pitch families', () => {
    const fourSeam = buildPitchTrailProfile(
      makeInput(basePitch({ name: '4-Seam Fastball', horizontal_break_in: -7.5, induced_vertical_break_in: 16 })),
    );
    const slider = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Slider', horizontal_break_in: 5.5, induced_vertical_break_in: -1 })),
    );
    const knuckleCurve = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Knuckle Curve', horizontal_break_in: -8, induced_vertical_break_in: -12 })),
    );

    assert.equal(knuckleCurve.family, 'KNUCKLE_CURVE');
    assert.equal(fourSeam.style.primaryColor, '#E2E8F0');
    assert.equal(fourSeam.style.accentColor, '#38BDF8');
    assert.equal(fourSeam.style.mirageColor, '#38BDF8');
    assert.equal(slider.style.primaryColor, '#F59E0B');
    assert.equal(slider.style.mirageColor, '#F59E0B');
    assert.equal(knuckleCurve.style.primaryColor, '#E62626');
    assert.equal(knuckleCurve.style.mirageColor, '#E62626');

    const sweeper = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spin Monster Sweeper', horizontal_break_in: 18.2, induced_vertical_break_in: 4.5 })),
    );
    assert.equal(sweeper.family, 'SWEEPER');
    assert.equal(sweeper.style.mirageColor, '#A855F7');

    const curve = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spike Curveball', horizontal_break_in: -8, induced_vertical_break_in: -12 })),
    );
    assert.equal(curve.family, 'CURVE');
    assert.equal(curve.style.linePattern, 'solid', 'curveball must render as one continuous ribbon');

    const previewLook = resolvePitchTrailLook({
      name: 'Knuckle Curve',
      velocityMph: knuckleCurve.velocityMph,
      spinRpm: 2400,
      horizontalBreakIn: knuckleCurve.effectiveHorizontalBreakIn,
      verticalBreakIn: knuckleCurve.effectiveVerticalBreakIn,
    });
    assert.equal(previewLook.family, 'KNUCKLE_CURVE');
    assert.equal(previewLook.color, knuckleCurve.style.primaryColor);
    assert.equal(previewLook.accentColor, knuckleCurve.style.accentColor);
    assert.equal(previewLook.width, knuckleCurve.style.widthFt);
  });

  it('assigns late-break power by family and carries it into the preview path', () => {
    const expected: Array<[PitchTrailFamily, number]> = [
      ['SWEEPER', 3.0],
      ['SLIDER', 2.6],
      ['CURVE', 2.6],
      ['KNUCKLE_CURVE', 2.6],
      ['FOUR_SEAM', 2.0],
      ['SINKER', 2.0],
      ['CUTTER', 2.0],
      ['CHANGEUP', 2.0],
      ['SPLITTER', 2.0],
      ['OTHER', 2.0],
    ];
    for (const [family, power] of expected) {
      assert.equal(breakPowerForFamily(family), power, family);
    }

    const sweeper = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spin Monster Sweeper', category: 'BREAKING', horizontal_break_in: 17.5, induced_vertical_break_in: 3 })),
    );
    const slider = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Slider', category: 'BREAKING', horizontal_break_in: 5.5, induced_vertical_break_in: -1 })),
    );
    const curve = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spike Curveball', category: 'BREAKING', horizontal_break_in: -8, induced_vertical_break_in: -12 })),
    );
    const knuckleCurve = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Knuckle Curve', category: 'BREAKING', horizontal_break_in: -8, induced_vertical_break_in: -12 })),
    );
    const fastball = buildPitchTrailProfile(
      makeInput(basePitch({ name: '4-Seam Fastball', category: 'FASTBALL', horizontal_break_in: -7.5, induced_vertical_break_in: 16 })),
    );

    assert.equal(sweeper.path.breakPower, 3.0);
    assert.equal(slider.path.breakPower, 2.6);
    assert.equal(curve.path.breakPower, 2.6);
    assert.equal(knuckleCurve.path.breakPower, 2.6);
    assert.equal(fastball.path.breakPower, 2.0);
    assert.equal(resolvePitchTrailLook({
      name: 'Spin Monster Sweeper',
      category: 'BREAKING',
      horizontalBreakIn: 17.5,
      verticalBreakIn: 3,
    }).family, 'SWEEPER');
  });

  it('keeps fallback Slider and Sweeper movement inside the realistic ranges', () => {
    const sweeper = movementForPitch('Sweeper');
    const slider = movementForPitch('Slider');
    const sliderNamed = movementForPitch('Traditional Slider');
    assert.ok(sweeper.hb >= 10 && sweeper.hb <= 18, `sweeper hb=${sweeper.hb}`);
    assert.ok(sweeper.ivb >= 0 && sweeper.ivb <= 4, `sweeper ivb=${sweeper.ivb}`);
    assert.ok(slider.hb >= 2 && slider.hb <= 7, `slider hb=${slider.hb}`);
    assert.ok(slider.ivb >= -3 && slider.ivb <= 2, `slider ivb=${slider.ivb}`);
    assert.deepEqual(slider, sliderNamed);
  });

  it('gives every trail family a unique primary color and keeps a neutral fallback look', () => {
    const names = [
      '4-Seam Fastball',
      'Power Sinker',
      'Cutter',
      'Slider',
      'Spin Monster Sweeper',
      'Spike Curveball',
      'Knuckle Curve',
      'Circle Changeup',
      'Split-Finger Fastball',
      'Mystery Pitch',
    ];
    const colors = names.map((name) => {
      const profile = buildPitchTrailProfile(
        makeInput(basePitch({ name, horizontal_break_in: 0, induced_vertical_break_in: 0 })),
      );
      return profile.style.primaryColor;
    });
    assert.equal(new Set(colors).size, names.length);
    assert.equal(DEFAULT_PITCH_TRAIL_LOOK.family, 'OTHER');
    assert.equal(
      resolvePitchTrailLook({
        name: 'Unknown',
        horizontalBreakIn: 0,
        verticalBreakIn: 0,
      }).family,
      'OTHER',
    );
  });

  it('starts at release, ends at the selected target, and mirrors LHP break', () => {
    const pitch = basePitch({ name: 'Power Sinker', horizontal_break_in: -14, induced_vertical_break_in: 6 });
    const right = buildPitchTrailProfile(makeInput(pitch, { pitcherHand: 'R' }));
    const left = buildPitchTrailProfile(makeInput(pitch, { pitcherHand: 'L', release: [2.1, 5.9, -54.5] }));

    const rightStart = right.samples[0];
    const rightEnd = right.samples[right.samples.length - 1];
    assert.ok(Math.abs(rightStart.x - release[0]) < 1e-6);
    assert.ok(Math.abs(rightStart.y - release[1]) < 1e-6);
    assert.ok(Math.abs(rightEnd.x - 0) < 1e-6);
    assert.ok(Math.abs(rightEnd.y - 2.5) < 1e-6);

    assert.equal(right.effectiveHorizontalBreakIn, -14);
    assert.equal(left.effectiveHorizontalBreakIn, -14);
    assert.ok(right.path.pfx[0] < 0);
    assert.ok(left.path.pfx[0] > 0);
    assert.equal(right.path.pfx[1], left.path.pfx[1]);
  });

  it('scales effective break with effectiveness and break magnitude', () => {
    const pitch = basePitch({ name: 'Spin Monster Sweeper', horizontal_break_in: 18.2, induced_vertical_break_in: 4.5 });
    const high = buildPitchTrailProfile(makeInput(pitch, { effectiveness: 100 }));
    const low = buildPitchTrailProfile(makeInput(pitch, { effectiveness: 40 }));
    assert.ok(
      Math.abs(high.effectiveHorizontalBreakIn) >
        Math.abs(low.effectiveHorizontalBreakIn),
    );
    assert.ok(high.style.widthFt >= low.style.widthFt);

    const smallBreak = buildPitchTrailProfile(
      makeInput(basePitch({ name: '4-Seam Fastball', horizontal_break_in: -3, induced_vertical_break_in: 8 })),
    );
    const bigBreak = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spin Monster Sweeper', horizontal_break_in: 18.2, induced_vertical_break_in: 6 })),
    );
    assert.ok(bigBreak.style.widthFt > smallBreak.style.widthFt);
    assert.ok(bigBreak.style.opacity >= smallBreak.style.opacity);
  });

  it('produces valid dashed segments and marker samples along the path', () => {
    const profile = buildPitchTrailProfile(
      makeInput(basePitch({ name: 'Spike Curveball', horizontal_break_in: -8, induced_vertical_break_in: -12 })),
    );
    const segments = buildPitchTrailSegments(profile.samples, 0.4, 0.4);
    assert.ok(segments.length > 4);
    for (const [start, end] of segments) {
      assert.ok(Number.isFinite(start.x) && Number.isFinite(end.x));
    }
    const markers = samplePitchTrailMarkers(profile.samples, 2);
    assert.ok(markers.length > 3);
    assert.ok(markers.every((m) => Number.isFinite(m.x) && Number.isFinite(m.y) && Number.isFinite(m.z)));
  });

  it('classifies unknown names by movement quadrant', () => {
    const sneakySlider = basePitch({ name: 'Breaking Ball', category: 'BREAKING', horizontal_break_in: 15, induced_vertical_break_in: 2 });
    assert.equal(classifyPitchFamily(sneakySlider, 15, 2), 'SWEEPER');
    const drop = basePitch({ name: 'Breaking Ball', category: 'BREAKING', horizontal_break_in: -2, induced_vertical_break_in: -10 });
    assert.equal(classifyPitchFamily(drop, -2, -10), 'CURVE');
  });

  it('gives every fallback pitch type distinct movement and preview geometry', () => {
    const names = [
      'Four-Seam Fastball',
      'Power Sinker',
      'Cutter',
      'Slider',
      'Spin Monster Sweeper',
      'Spike Curveball',
      'Knuckle Curve',
      'Changeup',
      'Circle Change',
      'Splitter',
      'Ghost Fork',
      'Slurve',
      'Screwball',
    ];
    const signatures = names.map((name) => {
      const movement = movementForPitch(name);
      return `${name}:${movement.hb}:${movement.ivb}`;
    });
    const uniqueMovements = new Set(
      names.map((name) => {
        const movement = movementForPitch(name);
        return `${movement.hb}:${movement.ivb}`;
      }),
    );
    assert.equal(
      uniqueMovements.size,
      names.length,
      `fallback movements must be unique: ${signatures.join(', ')}`,
    );

    const midpoints = names.map((name) => {
      const profile = buildPitchTrailProfile(
        makeInput(
          basePitch({
            name,
            horizontal_break_in: undefined,
            induced_vertical_break_in: undefined,
          }),
        ),
      );
      const mid = profile.samples[Math.floor(profile.samples.length / 2)];
      return `${profile.effectiveHorizontalBreakIn.toFixed(2)}:${profile.effectiveVerticalBreakIn.toFixed(2)}:${mid.x.toFixed(2)}:${mid.y.toFixed(2)}`;
    });
    assert.equal(new Set(midpoints).size, names.length);
  });
});
