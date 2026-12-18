export type SettingsGroupId = 'roster' | 'boxscore' | 'analytics' | 'reset';
export type SettingsPanelId =
  | 'lineups'
  | 'rotation'
  | 'boxscore'
  | 'feed'
  | 'trajectory'
  | 'strategy'
  | 'reset';

export interface SettingsMenuSubTab<Id extends string = string> {
  id: Id;
  label: string;
}

export interface SettingsMenuGroup {
  id: SettingsGroupId;
  label: string;
  accentKey: 'amber' | 'blue' | 'cyan' | 'redLight';
  tabs: SettingsMenuSubTab[];
}

/** Batting Practice is unmounted from the settings card list, but retained in code. */
export const SHOW_BATTING_PRACTICE = false;

export const SETTINGS_MENU_GROUPS: SettingsMenuGroup[] = [
  {
    id: 'roster',
    label: 'ROSTER',
    accentKey: 'amber',
    tabs: [
      { id: 'lineups', label: 'Lineups' },
      { id: 'rotation', label: 'Rotation / Bullpen' },
    ],
  },
  {
    id: 'boxscore',
    label: 'BOX SCORE',
    accentKey: 'blue',
    tabs: [
      { id: 'boxscore', label: 'Box Score' },
      { id: 'feed', label: 'Pitch-by-Pitch Feed' },
    ],
  },
  {
    id: 'analytics',
    label: 'ANALYTICS',
    accentKey: 'cyan',
    tabs: [
      { id: 'trajectory', label: 'Pitch Trajectory (3D)' },
      { id: 'strategy', label: 'AI Strategy & Pitch Decider' },
    ],
  },
  {
    id: 'reset',
    label: 'RESET GAME',
    accentKey: 'redLight',
    tabs: [],
  },
];

export const RESET_GAME_ACTIONS = [
  { id: 'restart', label: 'Restart Current Game' },
  { id: 'new-matchup', label: 'New Matchup / Select Teams' },
] as const;
