import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { formatGameOverSummary, isGameplayActionDisabled } from '../gameOverState.ts';
import { useGameStore } from '../../../store/gameStore.ts';

describe('Game Over summary & action guards', () => {
  it('formats final score and winner for away win, home win, and tie', () => {
    const awayWin = formatGameOverSummary({
      away_team: 'New York Yankees',
      home_team: 'New York Mets',
      score: { away: 5, home: 3 },
    });
    assert.equal(awayWin.winnerText, 'NEW YORK YANKEES WIN');
    assert.equal(awayWin.scoreLine, 'New York Yankees 5 – New York Mets 3');

    const homeWin = formatGameOverSummary({
      away_team: 'New York Yankees',
      home_team: 'New York Mets',
      score: { away: 2, home: 4 },
    });
    assert.equal(homeWin.winnerText, 'NEW YORK METS WIN');

    const tie = formatGameOverSummary({
      away_team: 'Away',
      home_team: 'Home',
      score: { away: 1, home: 1 },
    });
    assert.equal(tie.winnerText, 'TIE GAME');
  });

  it('disables gameplay actions when game_over is true', () => {
    assert.equal(isGameplayActionDisabled({ game_over: true }), true);
    assert.equal(isGameplayActionDisabled({ game_over: false }), false);
    assert.equal(isGameplayActionDisabled(null), false);
  });

  it('prevents throwPitch and simAtBat from calling API when game_over is true', async () => {
    let fetchCalled = false;
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async () => {
      fetchCalled = true;
      throw new Error('fetch should not be called when game_over is true');
    }) as typeof fetch;

    const prevState = useGameStore.getState();
    try {
      useGameStore.setState({
        selectedPitchName: '',
        isPitching: false,
        pitchPhase: 'IDLE',
        controlMode: 'PITCHING',
        battingDrill: null,
        gameState: {
          inning: 9,
          top_bottom: 'BOT',
          outs: 3,
          balls: 0,
          strikes: 0,
          score: { home: 4, away: 2 },
          bases: { first: null, second: null, third: null },
          current_batter: null as never,
          current_pitcher: null as never,
          game_over: true,
          home_team: 'New York Mets',
          away_team: 'New York Yankees',
        },
      });

      assert.equal(prevState.selectedPitchName, '');
      await useGameStore.getState().throwPitch();
      await useGameStore.getState().simAtBat();
      assert.equal(fetchCalled, false);
    } finally {
      globalThis.fetch = origFetch;
      useGameStore.setState({
        gameState: prevState.gameState,
        isPitching: prevState.isPitching,
        pitchPhase: prevState.pitchPhase,
      });
    }
  });
});
