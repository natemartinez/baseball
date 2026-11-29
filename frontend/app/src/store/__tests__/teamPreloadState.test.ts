import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { indexTeamsAndStrategies, runPreloadStep } from '../gameStore.ts';
import type { TeamInfo } from '../../types/api.ts';

describe('indexTeamsAndStrategies', () => {
  it('builds O(1) lookup maps keyed by team id, abbreviation, and lowercase name', () => {
    const teams: TeamInfo[] = [
      {
        id: 1,
        name: 'New York Mets',
        abbreviation: 'NYM',
        strategy_profile: {
          team_id: 1,
          team_abbr: 'NYM',
          team_name: 'New York Mets',
          philosophy_label: 'Offspeed & Command',
          analytics: {
            pitch_category_multipliers: { Fastball: 0.9, Breaking: 1.2, OffSpeed: 1.3 },
            zone_type_multipliers: {},
            platoon_strictness: 1.2,
            chase_aggression: 1.1,
            plate_patience_logit: -0.1,
            shift_aggressiveness: 0.7,
            baserunning_aggression: 1.0,
          },
          manager: {
            aggression_when_behind: 1.0,
            momentum_sensitivity: 0.8,
            infield_in_bias: 0.8,
            no_doubles_bias: 0.8,
          },
        },
      },
    ];

    const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(teams);
    assert.equal(teamsById[1]?.abbreviation, 'NYM');
    assert.equal(teamStrategiesByKey['NYM']?.philosophy_label, 'Offspeed & Command');
    assert.equal(teamStrategiesByKey['new york mets']?.team_id, 1);
  });

  it('transitions preload state from loading to error and resets cleanly on retry', async () => {
    const failed = await runPreloadStep(async () => {
      throw new Error('Backend offline');
    });
    assert.equal(failed.isPreloading, false);
    assert.equal(failed.preloadError, 'Backend offline');

    const recovered = await runPreloadStep(async () => undefined);
    assert.equal(recovered.isPreloading, false);
    assert.equal(recovered.preloadError, null);
  });
});
