import { describe, it } from 'node:test';
import assert from 'node:assert';
import { useGameStore } from '../gameStore.ts';

function seedPendingPitch(options: {
  pitchResult: string;
  balls: number;
  strikes: number;
  rating?: { starQuarters: number; barPct: number };
}) {
  const rating = options.rating ?? { starQuarters: 17, barPct: 95 };
  const arsenalItem = {
    name: 'Slider',
    velocity_mph: 86,
    spin_rpm: 2500,
    break_rating: 78,
    control_rating: 80,
    command: 80,
  };
  const gameState = {
    balls: options.balls,
    strikes: options.strikes,
    outs: 0,
    current_pitcher: {
      id: 1,
      name: 'Test Pitcher',
      control: 80,
      stamina: 80,
      arsenal: [arsenalItem],
    },
    strategy_intent: {
      recommended_pitch: 'Slider',
      recommended_zone: 'heart',
      situation_tag: 'NEUTRAL',
    },
  };
  const pitchDetails = {
    pitch_name: 'Slider',
    pitch_result: options.pitchResult,
    gameday_packet: null,
  };
  useGameStore.setState({
    gameState: gameState as never,
    pendingResolution: {
      pitch_details: pitchDetails as never,
      game_state: gameState as never,
    } as never,
    pitcherStamina: { 1: 100 },
    pitcherConfidence: { 1: { overall: 50, Slider: 50 } },
    pitcherConsecutiveMisses: { 1: {} },
    pitcherPitchRatings: { 1: { Slider: rating } },
    pitchFeed: [],
    currentAtBatPitches: [],
    lastPitchEndedAtBat: false,
    latestPitch: null,
    gamedayLog: [],
    isPitching: true,
    pitchPhase: 'RESOLVING',
  });
}

describe('gameStore persistent pitch rating updates', () => {
  it('applies a swinging-strikeout +33% bar delta and wraps into +0.25 star', () => {
    seedPendingPitch({ pitchResult: 'SWINGING_STRIKE', balls: 0, strikes: 0 });
    useGameStore.getState().revealPitch();
    const rating = useGameStore.getState().pitcherPitchRatings[1].Slider;
    assert.deepStrictEqual(rating, { starQuarters: 18, barPct: 28 });
  });

  it('applies the same bar delta to a called strikeout without rewriting pitch_result', () => {
    seedPendingPitch({ pitchResult: 'CALLED_STRIKE', balls: 0, strikes: 0 });
    useGameStore.getState().revealPitch();
    const state = useGameStore.getState();
    assert.deepStrictEqual(state.pitcherPitchRatings[1].Slider, {
      starQuarters: 18,
      barPct: 28,
    });
    assert.strictEqual(state.latestPitch?.pitch_result, 'CALLED_STRIKE');
  });

  it('uses the normal scaled called-strike delta when it is not a strikeout', () => {
    seedPendingPitch({ pitchResult: 'CALLED_STRIKE', balls: 1, strikes: 1 });
    useGameStore.getState().revealPitch();
    const rating = useGameStore.getState().pitcherPitchRatings[1].Slider;
    assert.deepStrictEqual(rating, { starQuarters: 18, barPct: 4.9 });
  });

  it('does not change ratings for other pitches', () => {
    seedPendingPitch({ pitchResult: 'SWINGING_STRIKE', balls: 0, strikes: 0 });
    useGameStore.getState().revealPitch();
    const map = useGameStore.getState().pitcherPitchRatings[1];
    assert.deepStrictEqual(Object.keys(map), ['Slider']);
  });
});
