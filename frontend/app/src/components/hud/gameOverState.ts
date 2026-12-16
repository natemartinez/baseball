import type { GameState } from '../../types/api';

export interface GameOverSummary {
  awayTeam: string;
  homeTeam: string;
  awayScore: number;
  homeScore: number;
  winnerText: string;
  scoreLine: string;
}

export function formatGameOverSummary(
  gameState: Pick<GameState, 'away_team' | 'home_team' | 'score'> | null | undefined,
): GameOverSummary {
  const awayTeam = gameState?.away_team || 'Away';
  const homeTeam = gameState?.home_team || 'Home';
  const awayScore = gameState?.score?.away ?? 0;
  const homeScore = gameState?.score?.home ?? 0;

  let winnerText = 'TIE GAME';
  if (awayScore > homeScore) {
    winnerText = `${awayTeam.toUpperCase()} WIN`;
  } else if (homeScore > awayScore) {
    winnerText = `${homeTeam.toUpperCase()} WIN`;
  }

  return {
    awayTeam,
    homeTeam,
    awayScore,
    homeScore,
    winnerText,
    scoreLine: `${awayTeam} ${awayScore} – ${homeTeam} ${homeScore}`,
  };
}

export function isGameplayActionDisabled(
  gameState: Pick<GameState, 'game_over'> | null | undefined,
): boolean {
  return Boolean(gameState?.game_over);
}
