from backend.engine.game_engine.fielding_logic.main import (
    ALIGNMENT_OFFSETS,
    ActiveDefense,
    STANDARD_FIELDER_COORDINATES,
)
from backend.engine.game_engine.game_logic.game_flow import GameFlowState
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

    # Baseline equivalence with situational args when team_strategy/flow/override are None
    situational_none = ActiveDefense.from_lineup(
        _lineup(),
        pitcher=Player(name="P", position="P"),
        batter=Player(name="B", position="RF", vitals={"bats": "L"}),
        outs=1,
        bases={"third": {"name": "R3"}},
        inning=9,
        score_diff=1,
        team_strategy=None,
        flow_state=None,
        defense_override=None,
    )
    assert situational_none.alignment == "STANDARD"
    assert situational_none.get_fielder("SS").x == standard.get_fielder("SS").x
    assert situational_none.get_fielder("SS").y == standard.get_fielder("SS").y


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

    # Switch hitter bats R vs LHP -> pulled toward LF (-X)
    lhp = Player(name="LHP", position="P", vitals={"throws": "L"})
    pull_shade_l = ActiveDefense.from_lineup(
        _lineup(), pitcher=lhp, batter=switch_batter, outs=0, bases={},
        team_strategy=infield_team,
    )
    assert pull_shade_l.alignment == "PULL_SHADE_L"
    assert pull_shade_l.get_fielder("SS").x < -45.0


def test_no_doubles_valid_override_flow_state_and_to_dict():
    late_team = TeamStrategyProfile(
        team_abbr="NYY", team_name="New York Yankees", philosophy_label="Protect Lead",
        analytics=TeamAnalyticsProfile(shift_aggressiveness=0.8),
        manager=TeamManagerProfile(infield_in_bias=0.4, no_doubles_bias=0.75),
    )
    flow = GameFlowState(score_diff=2, inning=8, outs=2, is_late_close=True)
    no_doubles = ActiveDefense.from_lineup(
        _lineup(),
        bases={"third": {"name": "R3"}},
        team_strategy=late_team,
        flow_state=flow,
    )
    assert no_doubles.alignment == "NO_DOUBLES"
    assert no_doubles.get_fielder("CF").y > STANDARD_FIELDER_COORDINATES["CF"][1]
    assert no_doubles.get_fielder("3B").x < STANDARD_FIELDER_COORDINATES["3B"][0]

    # Explicit valid override wins over situational/team alignment
    forced = ActiveDefense.from_lineup(
        _lineup(),
        team_strategy=late_team,
        flow_state=flow,
        defense_override="infield_in",
    )
    assert forced.alignment == "INFIELD_IN"
    assert "INFIELD_IN" in forced.alignment_reason

    payload = forced.to_dict()
    assert payload["alignment"] == "INFIELD_IN"
    assert payload["alignment_reason"] == forced.alignment_reason
    assert set(payload["fielders"].keys()) == set(STANDARD_FIELDER_COORDINATES.keys())
    assert payload["fielders"]["SS"]["y"] == forced.get_fielder("SS").y
    assert "STANDARD" in ALIGNMENT_OFFSETS

