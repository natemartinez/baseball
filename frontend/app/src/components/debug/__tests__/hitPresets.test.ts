import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  HIT_PRESETS,
  MAX_GROUND_DISTANCE_FT,
  buildActiveBattedBallFromBackendTrace,
  buildActiveBattedBallFromPreset,
} from '../hitPresets';

describe('Hit Presets for Debug Launcher', () => {
  it('aligns MAX_GROUND_DISTANCE_FT and outfield fielderStart with expanded stadium stations', () => {
    assert.equal(MAX_GROUND_DISTANCE_FT, 420.0);
    const lineDrive = HIT_PRESETS.find((p) => p.id === 'line_drive_gap')!;
    const flyBall = HIT_PRESETS.find((p) => p.id === 'fly_ball_rf')!;
    assert.deepEqual(lineDrive.fielderStart, [-122.0, 268.0]);
    assert.deepEqual(flyBall.fielderStart, [122.0, 268.0]);
  });

  it('provides all 5 core contact archetypes backed by Nathan 3D presets', () => {
    const ids = HIT_PRESETS.map((p) => p.id);
    assert.ok(ids.includes('ss_chopper'));
    assert.ok(ids.includes('1b_grounder'));
    assert.ok(ids.includes('line_drive_gap'));
    assert.ok(ids.includes('fly_ball_rf'));
    assert.ok(ids.includes('moonshot_hr'));

    for (const preset of HIT_PRESETS) {
      assert.ok(
        preset.samples.length >= 16 && preset.samples.length <= 48,
        `${preset.id} sample count ${preset.samples.length} outside [16, 48]`,
      );
      let prevT = -Infinity;
      for (const sample of preset.samples) {
        assert.ok(sample[2] >= 0.0, `${preset.id} z must be >= 0`);
        assert.ok(sample[3] >= prevT, `${preset.id} timestamps must be monotonic`);
        prevT = sample[3];
      }
    }
  });

  it('validates ss_chopper and 1b_grounder infield characteristics', () => {
    const chopper = HIT_PRESETS.find((p) => p.id === 'ss_chopper')!;
    assert.equal(chopper.isGrounder, true);
    assert.ok(chopper.launchAngle <= 10);
    assert.ok(chopper.hangTime <= 1.8);
    assert.ok(chopper.distance < 140);
    const lastChopper = chopper.samples[chopper.samples.length - 1];
    assert.ok(Math.abs(lastChopper[0] - (-41.35)) < 1.0);
    assert.ok(Math.abs(lastChopper[1] - 117.42) < 1.0);
    assert.equal(lastChopper[2], 0);
    assert.ok(chopper.events?.some((e) => e.type === 'TOUCHDOWN'));

    const grounder = HIT_PRESETS.find((p) => p.id === '1b_grounder')!;
    assert.equal(grounder.isGrounder, true);
    assert.ok(grounder.launchAngle <= 10);
    assert.ok(grounder.hangTime <= 1.5);
    assert.ok(grounder.distance < 115);
    const lastB1 = grounder.samples[grounder.samples.length - 1];
    assert.ok(Math.abs(lastB1[0] - 72.48) < 1.0);
    assert.ok(Math.abs(lastB1[1] - 74.54) < 1.0);
  });

  it('validates line_drive_gap wall carom, fly_ball_rf, and moonshot_hr archetypes', () => {
    const lineDrive = HIT_PRESETS.find((p) => p.id === 'line_drive_gap')!;
    const wallEvt = lineDrive.events?.find((e) => e.type === 'WALL_HIT');
    assert.ok(wallEvt, 'line_drive_gap must carry WALL_HIT carom event');
    const lastGap = lineDrive.samples[lineDrive.samples.length - 1];
    assert.ok(
      Math.hypot(lastGap[0], lastGap[1]) < Math.hypot(wallEvt.p[0], wallEvt.p[1]),
      'Post-wall rebound sample must end inward from wall impact',
    );

    const flyBall = HIT_PRESETS.find((p) => p.id === 'fly_ball_rf')!;
    assert.equal(flyBall.isGrounder, false);
    assert.ok(flyBall.apexHeight >= 60);

    const moonshot = HIT_PRESETS.find((p) => p.id === 'moonshot_hr')!;
    assert.equal(moonshot.isGrounder, false);
    assert.ok(moonshot.apexHeight >= 80);
    assert.ok(moonshot.distance >= 425);
    assert.ok(moonshot.events?.some((e) => e.type === 'OVER_WALL_HR'));
  });

  it('maps preset and backend debug traces with events and spin into ActiveBattedBallData', () => {
    const lineDrive = HIT_PRESETS.find((p) => p.id === 'line_drive_gap')!;
    const fromPreset = buildActiveBattedBallFromPreset(lineDrive, 42);
    assert.equal(fromPreset.id, 'debug-hit-line_drive_gap-42');
    assert.equal(fromPreset.hangTime, lineDrive.hangTime);
    assert.equal(fromPreset.events?.length, lineDrive.events?.length);
    assert.equal(fromPreset.backspinRpm, lineDrive.backspinRpm);

    const fromBackend = buildActiveBattedBallFromBackendTrace(
      lineDrive,
      {
        hang_time_s: 4.1,
        samples: [[0, 0, 3, 0], [180, 320, 4, 2.2], [172, 310, 0, 4.1]],
        launch_angle_deg: 14.0,
        apex_height_ft: 29.0,
        distance_ft: 365.0,
        landing_x_ft: 180.0,
        landing_y_ft: 320.0,
        events: [{ t: 2.2, type: 'WALL_HIT', p: [180, 320, 4] }],
        backspin_rpm: 1320.0,
        sidespin_rpm: 410.0,
      },
      7,
    );
    assert.equal(fromBackend.id, 'debug-hit-line_drive_gap-7');
    assert.equal(fromBackend.events?.[0].type, 'WALL_HIT');
    assert.equal(fromBackend.backspinRpm, 1320.0);
    assert.equal(fromBackend.sidespinRpm, 410.0);
  });
});
