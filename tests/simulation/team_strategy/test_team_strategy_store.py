from backend.database.roster_store import RosterStore
from backend.engine.models.team_strategy import (
    NEUTRAL_TEAM_STRATEGY,
    TeamStrategyProfile,
    load_team_strategies,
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


def test_team_strategy_roundtrip_loader_keys_and_clear_cache():
    loaded = load_team_strategies()
    assert "NYY" in loaded
    assert "new york yankees" in loaded
    assert "NYM" in loaded
    assert "new york mets" in loaded

    roundtrip = TeamStrategyProfile.from_dict(loaded["NYY"].to_dict())
    assert roundtrip == loaded["NYY"]

    store = RosterStore()
    nym_by_id = store.get_team_strategy(1)
    assert nym_by_id.team_abbr == "NYM"
    assert nym_by_id.team_id == 1

    store.clear()
    assert store._team_strategies_by_id == {}
    assert store._team_strategies_by_name == {}
    assert store.get_team_strategy("2").team_abbr == "NYY"
