export type TeamUniformId = 'METS' | 'YANKEES' | 'DEFAULT';

export interface TeamUniform {
  id: TeamUniformId;
  jersey: string;
  sleeves: string;
  helmet: string;
  accent: string;
}

export const TEAM_UNIFORMS: Record<Exclude<TeamUniformId, 'DEFAULT'>, TeamUniform> = {
  METS: {
    id: 'METS',
    jersey: '#002D72',
    sleeves: '#FF5910',
    helmet: '#002D72',
    accent: '#FF5910',
  },
  YANKEES: {
    id: 'YANKEES',
    jersey: '#F8FAFC',
    sleeves: '#0C2340',
    helmet: '#0C2340',
    accent: '#0C2340',
  },
};

export const DEFAULT_TEAM_UNIFORM: TeamUniform = {
  id: 'DEFAULT',
  jersey: '#1E3A8A',
  sleeves: '#1E3A8A',
  helmet: '#1E3A8A',
  accent: '#E2E8F0',
};

/** Resolves a team's uniform consistently for batting and fielding roles. */
export function resolveTeamUniform(teamName?: string | null): TeamUniform {
  const normalized = String(teamName ?? '').trim().toLowerCase();
  if (normalized.includes('mets') || normalized === 'nym') {
    return TEAM_UNIFORMS.METS;
  }
  if (normalized.includes('yankees') || normalized === 'nyy') {
    return TEAM_UNIFORMS.YANKEES;
  }
  return DEFAULT_TEAM_UNIFORM;
}
