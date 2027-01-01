import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';

import {
  BASEBALL_SPIN_ATLAS,
  DEFAULT_PITCH_ANIMATION,
  frameIndexForElapsed,
  normalizeSpinAxisDeg,
  resolveSpinAnimationKey,
  resolveSpinAxisRow,
  resolveVisualSpinFps,
  resolveVisualSpinRevPerSec,
} from '../baseballSpinAtlas';
import {
  BASEBALL_MODEL_RADIUS,
  resolveBaseballFit,
  resolveVisualSpinRadPerSec,
} from '../../gamefield/baseballModel';
import { resolvePitchAnimation } from '../pitchAnimationResolver';

const FOUR_SEAM = {
  spin_axis_deg: 210,
  spin_axis: [-0.866025, -0.5, 0] as [number, number, number],
  spin_rate_rpm: 2480,
  angular_velocity_rad_s: 2480 * 2 * Math.PI / 60,
};

const CURVE = {
  spin_axis_deg: 30,
  spin_axis: [0.866025, 0.5, 0] as [number, number, number],
  spin_rate_rpm: 2840,
  angular_velocity_rad_s: 2840 * 2 * Math.PI / 60,
};

describe('Baseball spin atlas helpers', () => {
  it('uses compact 12-row, 16-frame, 48px atlas metadata', () => {
    assert.equal(BASEBALL_SPIN_ATLAS.columns, 16);
    assert.equal(BASEBALL_SPIN_ATLAS.rows, 12);
    assert.equal(BASEBALL_SPIN_ATLAS.frameSize, 48);
    assert.equal(BASEBALL_SPIN_ATLAS.axisStepDeg, 30);
  });

  it('maps spin axis angles to nearest atlas row with wrapping', () => {
    assert.equal(resolveSpinAxisRow(FOUR_SEAM), 7); // 210° = row 7
    assert.equal(resolveSpinAxisRow(CURVE), 1); // 30° = row 1
    assert.equal(resolveSpinAxisRow({ ...CURVE, spin_axis_deg: 330 }), 11);
    assert.equal(resolveSpinAxisRow({ ...CURVE, spin_axis_deg: 345 }), 0);
    assert.equal(resolveSpinAxisRow({ ...CURVE, spin_axis_deg: -30 }), 11);
    assert.equal(resolveSpinAxisRow({ ...CURVE, spin_axis_deg: 85 }), 3); // 90°
    assert.equal(resolveSpinAxisRow({ ...CURVE, spin_axis_deg: 235 }), 8); // 240°
    assert.equal(normalizeSpinAxisDeg(-30), 330);
    assert.equal(normalizeSpinAxisDeg(390), 30);
  });

  it('selects opposite direction rows for 4-seam and curveball', () => {
    assert.equal(
      (resolveSpinAxisRow(FOUR_SEAM) + 6) % 12,
      resolveSpinAxisRow(CURVE),
      '180° apart axes must land on opposite atlas rows',
    );
  });

  it('derives deterministic column frames and cache keys from animation', () => {
    const fps = resolveVisualSpinFps(FOUR_SEAM);
    assert.ok(fps > 0);
    assert.equal(frameIndexForElapsed(FOUR_SEAM, 0), 0);
    assert.equal(frameIndexForElapsed(FOUR_SEAM, 1000 / fps), 1);
    assert.equal(
      frameIndexForElapsed(FOUR_SEAM, (1000 / fps) * BASEBALL_SPIN_ATLAS.columns),
      0,
    );
    assert.ok(
      resolveVisualSpinRevPerSec(CURVE) > resolveVisualSpinRevPerSec(FOUR_SEAM),
      'higher RPM should produce a faster visual rate',
    );
    assert.equal(resolveVisualSpinRevPerSec({ ...FOUR_SEAM, spin_rate_rpm: 0 }), 0);
    assert.match(resolveSpinAnimationKey(FOUR_SEAM), /^row:7:fps:/);
    assert.equal(
      resolveSpinAnimationKey(FOUR_SEAM),
      resolveSpinAnimationKey({ ...FOUR_SEAM }),
    );
  });
});

describe('Pitch animation resolver for selected pitches', () => {
  it('prefers the backend animation property and preserves per-pitch direction', () => {
    const resolved = resolvePitchAnimation(FOUR_SEAM);
    assert.ok(resolved);
    assert.equal(resolved?.spin_axis_deg, 210);
    assert.equal(resolved?.spin_rate_rpm, 2480);
    assert.equal(
      resolveSpinAxisRow(resolved),
      7,
    );
  });

  it('derives distinct animations from legacy physical fields without pitch names', () => {
    const fourSeam = resolvePitchAnimation({
      spin_axis_deg: 215,
      spin_rate_rpm: 2480,
      spin_rpm: 2480,
    });
    const curve = resolvePitchAnimation({
      spin_axis_deg: 30,
      spin_rate_rpm: 2840,
      spin_rpm: 2840,
    });
    assert.ok(fourSeam && curve);
    assert.notEqual(resolveSpinAxisRow(fourSeam), resolveSpinAxisRow(curve));
    assert.notEqual(fourSeam?.spin_rate_rpm, curve?.spin_rate_rpm);

    const camel = resolvePitchAnimation({ spinAxisDeg: 235, spinRateRpm: 2310 });
    assert.equal(camel?.spin_axis_deg, 235);
    assert.equal(camel?.spin_rate_rpm, 2310);
  });

  it('derives from break data and returns null when no animation data exists', () => {
    const derived = resolvePitchAnimation({
      category: 'FASTBALL',
      spin_rpm: 2500,
      horizontal_break_in: -7.5,
      induced_vertical_break_in: 16,
    });
    assert.ok(derived);
    assert.ok(
      Math.abs(
        derived!.spin_axis_deg -
          (((Math.atan2(16, -7.5) * 180) / Math.PI + 90) % 360),
      ) < 0.01,
    );
    assert.equal(resolvePitchAnimation({}), null);
    assert.equal(resolvePitchAnimation(null), null);
  });
});

describe('Baseball 3D model fit and assets', () => {
  it('normalizes the GLB radius and centers it at the origin', () => {
    const fit = resolveBaseballFit(0.12);
    assert.ok(Math.abs(fit.scale * BASEBALL_MODEL_RADIUS - 0.12) < 1e-9);
    assert.equal(fit.offset.length, 3);
    assert.ok(fit.offset.every((value) => Math.abs(value) < 1e-3));
    const batted = resolveBaseballFit(0.22);
    assert.ok(batted.scale > fit.scale);
    assert.ok(
      Math.abs(batted.scale / fit.scale - 0.22 / 0.12) < 1e-9,
    );
  });

  it('derives visual 3D spin rate from the same pitch animation', () => {
    assert.ok(resolveVisualSpinRadPerSec(FOUR_SEAM) > 0);
    assert.ok(
      resolveVisualSpinRadPerSec(CURVE) >
        resolveVisualSpinRadPerSec(FOUR_SEAM),
    );
    assert.equal(
      resolveVisualSpinRadPerSec({ ...DEFAULT_PITCH_ANIMATION, spin_rate_rpm: 0 }),
      0,
    );
  });

  it('ships optimized runtime GLB and atlas assets', () => {
    const runtimeGlb = readFileSync(
      new URL('../../../../assets/baseball-runtime.glb', import.meta.url),
    );
    assert.equal(runtimeGlb.subarray(0, 4).toString('ascii'), 'glTF');
    assert.ok(
      statSync(new URL('../../../../assets/baseball-runtime.glb', import.meta.url)).size <
        1_000_000,
      'runtime baseball GLB should be much smaller than the 10.5MB source',
    );
    const atlasPng = readFileSync(
      new URL('../../../../assets/baseball-spin-atlas.png', import.meta.url),
    );
    assert.equal(atlasPng.subarray(1, 4).toString('ascii'), 'PNG');
    const width = atlasPng.readUInt32BE(16);
    const height = atlasPng.readUInt32BE(20);
    assert.equal(width, BASEBALL_SPIN_ATLAS.columns * BASEBALL_SPIN_ATLAS.frameSize);
    assert.equal(height, BASEBALL_SPIN_ATLAS.rows * BASEBALL_SPIN_ATLAS.frameSize);
  });
});

describe('Baseball asset and UI wiring', () => {
  it('resolves the runtime GLB with require + cached GLTFLoader on web and native', () => {
    const webAsset = readFileSync(
      new URL('../../gamefield/baseballAsset.web.ts', import.meta.url),
      'utf8',
    );
    const nativeAsset = readFileSync(
      new URL('../../gamefield/baseballAsset.native.ts', import.meta.url),
      'utf8',
    );
    const meshSource = readFileSync(
      new URL('../../gamefield/BaseballMesh.tsx', import.meta.url),
      'utf8',
    );
    assert.match(webAsset, /require\('\.\.\/\.\.\/\.\.\/assets\/baseball-runtime\.glb'\)/);
    assert.match(nativeAsset, /require\('\.\.\/\.\.\/\.\.\/assets\/baseball-runtime\.glb'\)/);
    assert.match(meshSource, /GLTFLoader/);
    assert.match(meshSource, /ballScenePromise/);
    assert.match(meshSource, /preloadBaseballModel/);
  });

  it('uses BaseballMesh and animation-driven spin in gamefield visualizers', () => {
    const pitch = readFileSync(
      new URL('../../gamefield/PitchVisualizer.tsx', import.meta.url),
      'utf8',
    );
    const batted = readFileSync(
      new URL('../../gamefield/BattedBallVisualizer.tsx', import.meta.url),
      'utf8',
    );
    const scene = readFileSync(
      new URL('../../gamefield/FieldScene.tsx', import.meta.url),
      'utf8',
    );
    const types = readFileSync(
      new URL('../../gamefield/types.ts', import.meta.url),
      'utf8',
    );
    assert.match(pitch, /<BaseballMesh[\s\S]*?radius=\{0\.22\}/);
    assert.match(pitch, /setFromAxisAngle\(spinAxis, elapsedRef\.current \* spinRate\)/);
    assert.match(pitch, /resolveVisualSpinRadPerSec/);
    assert.match(batted, /<BaseballMesh[\s\S]*?radius=\{ballRadius\}/);
    assert.match(batted, /BATTED_BALL_SPIN_RAD_PER_SEC/);
    assert.match(scene, /preloadBaseballModel/);
    assert.match(scene, /animation=\{activePitch\.animation\}/);
    assert.match(types, /animation\?: PitchAnimation \| null/);
  });

  it('renders pitch icons in the pitch info container and keeps chip spin mapping data-driven', () => {
    const widget = readFileSync(
      new URL('../../hud/PitchSelectorWidget.tsx', import.meta.url),
      'utf8',
    );
    const state = readFileSync(
      new URL('../../hud/pitchSelectorState.ts', import.meta.url),
      'utf8',
    );
    const icon = readFileSync(
      new URL('../BaseballSpinIcon.tsx', import.meta.url),
      'utf8',
    );
    assert.match(widget, /<BaseballSpinIcon[\s\S]*?animation=\{row\.animation\}/);
    assert.match(state, /animation: resolvePitchAnimation\(item\)/);
    const chipSection = widget.slice(
      widget.indexOf('const ArsenalChip'),
      widget.indexOf('function formatVelocityRange'),
    );
    assert.doesNotMatch(chipSection, /BaseballSpinIcon/);
    assert.doesNotMatch(chipSection, /chipEffectivenessTrack/);
    assert.doesNotMatch(chipSection, /barPct/);
    assert.match(chipSection, /<PitchStarRating/);
    assert.doesNotMatch(widget, /styles\.pitchNameCircleFallback/);
    assert.match(icon, /resolveSpinAxisRow/);
    assert.match(icon, /useBaseballSpinFrame/);
    // No pitch-name -> spin mapping in the selector widget.
    assert.doesNotMatch(widget, /4-Seam.*spin|spin.*4-Seam|pitch\.name.*spin/i);
  });

  it('replaces strike-zone and trajectory ball markers with the atlas sprite', () => {
    const grid = readFileSync(
      new URL('../../hud/StrikeZoneGridWidget.tsx', import.meta.url),
      'utf8',
    );
    const trajectory = readFileSync(
      new URL('../../menus/PitchTrajectoryWidget.tsx', import.meta.url),
      'utf8',
    );
    const screen = readFileSync(
      new URL('../../../screens/BaseballSimScreen.tsx', import.meta.url),
      'utf8',
    );
    assert.doesNotMatch(grid, /BALL_ICON/);
    assert.doesNotMatch(grid, /Image as SvgImage/);
    assert.match(grid, /<BaseballSpriteSvg[\s\S]*?animation=\{animation\}/);
    assert.match(grid, /selectedPitchAnimation\?: PitchAnimation \| null/);
    assert.match(grid, /selectedPitchAnimation \?\?/);
    assert.match(screen, /selectedPitchAnimation=\{selectedPitchAnimation\}/);
    assert.match(trajectory, /<BaseballSpriteSvg[\s\S]*?animation=\{animation\}/);
    assert.match(trajectory, /elapsedMs=\{progress \* geometry\.flightMs\}/);
  });
});
