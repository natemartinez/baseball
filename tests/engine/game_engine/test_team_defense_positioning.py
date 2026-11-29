from backend.engine.game_engine.fielding_logic.main import ActiveDefense
from backend.engine.models.player import Player
from backend.engine.models.team_strategy import (
    TeamAnalyticsProfile,
    TeamManagerProfile,
    TeamStrategyProfile,
)


def _lineup():
    return [Player(name=f"P {pos}", position=pos) for pos in ("1B", "2B", "3B", "SS", "LF", "CF", "RF")]


def test_default_from_lineup_remains_standard_and_handles_invalid_override():
    standard = ActiveDefense.from_lineup(_lineup())
    bad_override = ActiveDefense.from_lineup(_lineup(), defense_override="BOGUS_SHIFT")
    assert standard.alignment == "STANDARD"
    assert bad_override.alignment == "STANDARD"
    assert standard.get_fielder("SS").x == bad_override.get_fielder("SS").x


def test_infield_in_and_switch_hitter_pull_shade():
    infield_team = TeamStrategyProfile(
        team_abbr="NYM", team_name="New York Mets", philosophy_label="Aggressive Defense",
        analytics=TeamAnalyticsProfile(shift_aggressiveness=0.8),
        manager=TeamManagerProfile(infield_in_bias=0.85, no_doubles_bias=0.8),
    )
    infield_in = ActiveDefense.from_lineup(
        _lineup(), outs=1, bases={"first": None, "second": None, "third": {"name": "R3"}},
        inning=8, score_diff=0, team_strategy=infield_team,
    )
    assert infield_in.alignment == "INFIELD_IN"
    assert infield_in.get_fielder("SS").y < 115.0

    switch_batter = Player(name="Switch", position="SS", vitals={"bats": "S"})
    rhp = Player(name="RHP", position="P", vitals={"throws": "R"})
    # Switch hitter bats L vs RHP -> pulled toward RF (+X)
    pull_shade = ActiveDefense.from_lineup(
        _lineup(), pitcher=rhp, batter=switch_batter, outs=0, bases={},
        team_strategy=infield_team,
    )
    assert pull_shade.alignment == "PULL_SHADE_R"
    assert pull_shade.get_fielder("2B").x > 45.0
