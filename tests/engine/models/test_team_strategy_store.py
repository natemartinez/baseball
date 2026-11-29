from backend.database.roster_store import RosterStore
from backend.engine.models.team_strategy import (
    NEUTRAL_TEAM_STRATEGY,
    TeamStrategyProfile,
)


def test_team_strategy_from_sparse_dict_merges_neutral_defaults():
    profile = TeamStrategyProfile.from_dict({
        "team_abbr": "NYY",
        "team_name": "New York Yankees",
        "analytics": {"platoon_strictness": 1.3},
    })
    assert profile.analytics.platoon_strictness == 1.3
    assert profile.analytics.baserunning_aggression == 1.0
    assert profile.analytics.pitch_category_multipliers["Fastball"] == 1.0
    assert profile.manager.momentum_sensitivity == 0.5


def test_roster_store_preloads_strategies_with_o1_lookup_and_neutral_fallback():
    store = RosterStore()
    store.warmup(force=True)
    nyy = store.get_team_strategy("NYY")
    nym = store.get_team_strategy("New York Mets")
    unknown = store.get_team_strategy("Expansion Team")
    missing = store.get_team_strategy(None)

    assert nyy.team_abbr == "NYY"
    assert nym.team_abbr == "NYM"
    assert nyy.analytics != nym.analytics or nyy.manager != nym.manager
    assert unknown is NEUTRAL_TEAM_STRATEGY
    assert missing is NEUTRAL_TEAM_STRATEGY
