import { describe, it } from 'node:test';
import assert from 'node:assert/strict';

import {
  buildPitchTrailProfile,
  buildPitchTrailSegments,
  classifyPitchFamily,
  samplePitchTrailMarkers,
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
    assert.ok(colors.size >= 7, 'families should have distinct primary colors');
    const patterns = new Set(profiles.map((p) => p.style.linePattern));
    assert.ok(patterns.size >= 3, 'families should vary line pattern');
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
