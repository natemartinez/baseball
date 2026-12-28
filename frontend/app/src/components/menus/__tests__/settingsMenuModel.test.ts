import { describe, it } from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  RESET_GAME_ACTIONS,
  SETTINGS_MENU_GROUPS,
  SHOW_BATTING_PRACTICE,
} from '../settingsMenuModel.ts';
import { useGameStore } from '../../../store/gameStore.ts';

describe('Settings & Controls grouped menu model', () => {
  it('exposes exactly four launcher groups in order', () => {
    assert.deepStrictEqual(
      SETTINGS_MENU_GROUPS.map((group) => group.id),
      ['roster', 'boxscore', 'analytics', 'reset'],
    );
    assert.deepStrictEqual(
      SETTINGS_MENU_GROUPS.map((group) => group.label),
      ['ROSTER', 'BOX SCORE', 'ANALYTICS', 'RESET GAME'],
    );
  });

  it('wires paired tabs for Roster, Box Score, and Analytics', () => {
    const roster = SETTINGS_MENU_GROUPS.find((g) => g.id === 'roster');
    const boxscore = SETTINGS_MENU_GROUPS.find((g) => g.id === 'boxscore');
    const analytics = SETTINGS_MENU_GROUPS.find((g) => g.id === 'analytics');
    assert.deepStrictEqual(roster?.tabs.map((t) => t.label), ['Lineups', 'Rotation / Bullpen']);
    assert.deepStrictEqual(boxscore?.tabs.map((t) => t.label), ['Box Score', 'Pitch-by-Pitch Feed']);
    assert.deepStrictEqual(analytics?.tabs.map((t) => t.label), [
      'Pitch Trajectory (3D)',
      'AI Strategy & Pitch Decider',
    ]);
  });

  it('removes Batting Practice and Sim At-Bat from the settings menu', () => {
    assert.strictEqual(SHOW_BATTING_PRACTICE, false);
    const combinedText = JSON.stringify(SETTINGS_MENU_GROUPS).toLowerCase();
    assert.ok(!combinedText.includes('batting practice'));
    assert.ok(!combinedText.includes('batting drill'));
    assert.ok(!combinedText.includes('sim at-bat'));
    assert.ok(!SETTINGS_MENU_GROUPS.some((g) => g.id === 'batting-practice' || g.id === 'sim-at-bat'));
  });

  it('offers both Reset Game confirmation actions', () => {
    assert.strictEqual(SETTINGS_MENU_GROUPS.find((g) => g.id === 'reset')?.tabs.length, 0);
    assert.deepStrictEqual(
      RESET_GAME_ACTIONS.map((action) => action.label),
      ['Restart Current Game', 'New Matchup / Select Teams'],
    );
  });

  it('wires FIELDING ZONES ON/OFF toggle in SettingsMenuModal to showDebugZones and toggleDebugZones', () => {
    const initial = useGameStore.getState().showDebugZones;
    useGameStore.getState().toggleDebugZones();
    assert.strictEqual(useGameStore.getState().showDebugZones, !initial);
    useGameStore.getState().toggleDebugZones();
    assert.strictEqual(useGameStore.getState().showDebugZones, initial);

    const currentDir = path.dirname(fileURLToPath(import.meta.url));
    const source = fs.readFileSync(path.resolve(currentDir, '../SettingsMenuModal.tsx'), 'utf8');
    assert.match(source, /showDebugZones/);
    assert.match(source, /toggleDebugZones/);
    assert.match(source, /FIELDING ZONES/);
  });
});
