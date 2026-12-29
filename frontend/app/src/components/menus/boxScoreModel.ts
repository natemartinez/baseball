import type {
  BoxScore,
  BoxScoreBatterLine,
  BoxScorePitcherLine,
  GameState,
  TeamBoxScore,
  TeamLineup,
} from '../../types/api';

function teamMatches(lineupTeam: string, teamName: string): boolean {
  const a = (lineupTeam || '').trim().toLowerCase();
  const b = (teamName || '').trim().toLowerCase();
  return Boolean(a && b && (a === b || a.includes(b) || b.includes(a)));
}

function buildFallbackTeam(
  side: 'away' | 'home',
  gameState: GameState,
  lineups: TeamLineup[],
): TeamBoxScore {
  const teamName = side === 'away' ? gameState.away_team : gameState.home_team;
  const runs = side === 'away' ? gameState.score?.away ?? 0 : gameState.score?.home ?? 0;
  const lineup = lineups.find((entry) => teamMatches(entry.team_name, teamName));
  const currentBatter = gameState.current_batter;
  const batterMatches =
    currentBatter &&
    (teamMatches(currentBatter.team || '', teamName) ||
      (!currentBatter.team && lineup?.lineup.some((lp) => lp.player.id === currentBatter.id)));

  const batters: BoxScoreBatterLine[] = (lineup?.lineup ?? []).map((entry) => {
    const isCurrent =
      Boolean(batterMatches) && currentBatter &&
      (entry.player.id === currentBatter.id || entry.player.name === currentBatter.name);
    const stats = isCurrent ? currentBatter.stats : undefined;
    return {
      batting_order: entry.batting_order,
      id: entry.player.id,
      name: entry.player.name,
      jersey_number: entry.player.jersey_number,
      position: entry.player.position,
      team: teamName,
      at_bats: Number(stats?.at_bats ?? 0),
      runs: Number((stats as { runs?: number } | undefined)?.runs ?? 0),
      hits: Number(stats?.hits ?? 0),
      rbis: Number(stats?.rbis ?? 0),
      home_runs: Number(stats?.home_runs ?? 0),
      grounded_into_double_play: Number(
        (stats as { grounded_into_double_play?: number } | undefined)?.grounded_into_double_play ?? 0,
      ),
    };
  });

  const pitchers: BoxScorePitcherLine[] = [];
  const currentPitcher = gameState.current_pitcher;
  const pitcherMatches =
    currentPitcher && teamMatches(currentPitcher.team || '', teamName);
  if (currentPitcher && pitcherMatches) {
    pitchers.push({
      id: currentPitcher.id,
      name: currentPitcher.name,
      jersey_number: currentPitcher.jersey_number,
      position: currentPitcher.position,
      team: teamName,
      pitches_thrown: Number(currentPitcher.stats?.pitches_thrown ?? 0),
      strikeouts: Number(currentPitcher.stats?.strikeouts ?? 0),
      walks: Number(currentPitcher.stats?.walks ?? 0),
      hits_allowed: Number(currentPitcher.stats?.hits_allowed ?? 0),
      runs_allowed: Number(currentPitcher.stats?.runs_allowed ?? 0),
    });
  }

  return {
    team_name: teamName || (side === 'away' ? 'Away' : 'Home'),
    runs,
    hits: batters.reduce((sum, line) => sum + line.hits, 0),
    batters,
    pitchers,
  };
}

/**
 * Returns the authoritative box score when the backend provides it, otherwise
 * builds a live fallback using lined-up players plus current batter/pitcher stats.
 */
export function buildBoxScoreModel(
  gameState: GameState | null | undefined,
  lineups: TeamLineup[] = [],
): BoxScore | null {
  if (!gameState) return null;
  if (gameState.box_score?.home && gameState.box_score?.away) {
    return gameState.box_score;
  }
  return {
    away: buildFallbackTeam('away', gameState, lineups),
    home: buildFallbackTeam('home', gameState, lineups),
  };
}
