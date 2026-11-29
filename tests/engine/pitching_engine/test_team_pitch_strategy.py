import random

from backend.engine.game_engine.game_logic.game_flow import GameFlowState, ManagerOverrides
from backend.engine.models.team_strategy import (
    TeamAnalyticsProfile,
    TeamManagerProfile,
    TeamStrategyProfile,
)
from backend.engine.pitching_engine.engine import PitchingEngine
from backend.engine.pitching_engine.pitch_selection.matchup import evaluate_platoon_and_arsenal
from backend.engine.pitching_engine.pitch_selection.selection import select_pitch
from backend.engine.pitching_engine.pitch_selection.strategy import (
    PitchStrategy,
    calculate_strategy_and_intent,
)
from backend.engine.pitching_engine.pitcher_info.active_pitcher import ActivePitcherState


def _sample_pitcher():
    return {
        "name": "Test Pitcher",
        "vitals": {"throws": "R"},
        "arsenal": [
            {"name": "4-Seam Fastball", "category": "Fastball", "usage_pct": 0.45, "velocity_mph": 96.0, "spin_rpm": 2400},
            {"name": "Sweeper", "category": "Breaking", "usage_pct": 0.35, "velocity_mph": 84.0, "spin_rpm": 2900, "statcast": {"whiff_pct": 42.0}},
            {"name": "Changeup", "category": "OffSpeed", "usage_pct": 0.20, "velocity_mph": 86.0, "spin_rpm": 1800},
        ],
    }


def _sample_batter(bats="L"):
    return {"id": 10, "name": "Test Batter", "vitals": {"bats": bats}, "hot_zones": {"heart": 0.65, "lower-away": 0.21}}


def test_none_team_strategy_preserves_exact_baseline_plan_and_rng():
    p, b = _sample_pitcher(), _sample_batter()
    s1 = PitchStrategy(p, b, rng=random.Random(42))
    s2 = PitchStrategy(p, b, rng=random.Random(42), team_strategy=None, flow_state=None)
    assert s1.build_plan(1, 2) == s2.build_plan(1, 2)
    assert s1.choose_pitch(1, 2)["selected_pitch"] == s2.choose_pitch(1, 2)["selected_pitch"]


def test_team_analytics_and_command_drift_flow_adjust_weights_and_rationale():
    p, b = _sample_pitcher(), _sample_batter("R")
    offspeed_team = TeamStrategyProfile(
        team_abbr="NYM",
        team_name="New York Mets",
        philosophy_label="Offspeed & Command",
        analytics=TeamAnalyticsProfile(
            pitch_category_multipliers={"Fastball": 0.8, "Breaking": 1.35, "OffSpeed": 1.25},
            chase_aggression=1.2,
        ),
        manager=TeamManagerProfile(momentum_sensitivity=0.9),
    )
    drift_flow = GameFlowState(
        score_diff=0, inning=5, outs=1, is_late_close=False,
        consecutive_balls=2, recent_hard_contact=0,
        hard_contact_by_category={}, runs_allowed_this_inning=0,
        last_pa_result=None, active_triggers=("COMMAND_DRIFT",),
    )

    baseline = PitchStrategy(p, b).build_plan(2, 0)
    adjusted = PitchStrategy(p, b, team_strategy=offspeed_team, flow_state=drift_flow).build_plan(2, 0)

    assert adjusted["repertoire_probabilities"]["Sweeper"] > baseline["repertoire_probabilities"]["Sweeper"]
    assert "COMMAND_DRIFT" in adjusted["team_adjustments"]["active_triggers"]
    assert "Offspeed & Command" in adjusted["rationale"]
    assert ManagerOverrides(pitch_intent="STRIKE").pitch_intent == "STRIKE"

    fastball_hurt_flow = GameFlowState(
        score_diff=1, inning=6, outs=1, is_late_close=True,
        consecutive_balls=0, recent_hard_contact=2,
        hard_contact_by_category={"Fastball": 2},
        runs_allowed_this_inning=1, last_pa_result="DOUBLE",
        active_triggers=("HARD_CONTACT_ALERT", "FASTBALL_HARD_CONTACT"),
    )
    fastball_adj = PitchStrategy(p, b, team_strategy=offspeed_team, flow_state=fastball_hurt_flow).build_plan(1, 1)
    fastball_base = PitchStrategy(p, b).build_plan(1, 1)
    assert fastball_adj["repertoire_probabilities"]["4-Seam Fastball"] < fastball_base["repertoire_probabilities"]["4-Seam Fastball"]


def test_no_double_application_of_category_multipliers_between_matchup_and_build_plan():
    p, b = _sample_pitcher(), _sample_batter("R")
    team = TeamStrategyProfile(
        team_abbr="NYM",
        team_name="New York Mets",
        philosophy_label="Offspeed & Command",
        analytics=TeamAnalyticsProfile(
            pitch_category_multipliers={"Fastball": 0.5, "Breaking": 2.0, "OffSpeed": 1.5},
            platoon_strictness=1.0,
        ),
    )

    # Path A: team_strategy passed at PitchStrategy init (baked into matchup_plan)
    plan_from_init = PitchStrategy(p, b, team_strategy=team).build_plan(1, 1)

    # Path B: matchup_plan pre-baked via ActivePitcherState with team_strategy
    state = ActivePitcherState.from_player(p)
    state.prebake_lineup_game_plan([b], team_strategy=team)
    plan_from_state = PitchStrategy(p, b, active_state=state, team_strategy=team).build_plan(1, 1)

    assert plan_from_init["repertoire_probabilities"] == plan_from_state["repertoire_probabilities"]

    # Path C: passing team_strategy only at build_plan (not pre-baked) applies multipliers once
    plan_from_build = PitchStrategy(p, b).build_plan(1, 1, team_strategy=team)
    # Neither should square the 2.0x Breaking vs 0.5x Fastball ratio (4x vs 16x)
    ratio_init = (
        plan_from_init["repertoire_probabilities"]["Sweeper"]
        / plan_from_init["repertoire_probabilities"]["4-Seam Fastball"]
    )
    ratio_build = (
        plan_from_build["repertoire_probabilities"]["Sweeper"]
        / plan_from_build["repertoire_probabilities"]["4-Seam Fastball"]
    )
    assert abs(ratio_init - ratio_build) < 0.05


def test_platoon_strictness_scales_matchup_platoon_delta():
    p, b = _sample_pitcher(), _sample_batter("R")
    relaxed = TeamStrategyProfile(
        team_abbr="REL",
        team_name="Relaxed",
        analytics=TeamAnalyticsProfile(platoon_strictness=0.0),
    )
    strict = TeamStrategyProfile(
        team_abbr="STR",
        team_name="Strict",
        analytics=TeamAnalyticsProfile(platoon_strictness=2.0),
    )
    plan_relaxed = evaluate_platoon_and_arsenal(p, b, team_strategy=relaxed)
    plan_strict = evaluate_platoon_and_arsenal(p, b, team_strategy=strict)
    assert plan_strict.pitch_base_weights["Sweeper"] > plan_relaxed.pitch_base_weights["Sweeper"]
    assert plan_strict.baked_team_abbr == "STR"


def test_calculate_strategy_and_intent_and_select_pitch_honor_overrides():
    p, b = _sample_pitcher(), _sample_batter("R")
    team = TeamStrategyProfile(
        team_abbr="NYM",
        team_name="New York Mets",
        philosophy_label="Platoon Sequencing",
    )
    flow = GameFlowState(
        score_diff=0, inning=8, outs=1, is_late_close=True,
        active_triggers=("LATE_CLOSE_DEFENSE",),
    )

    rec_base = calculate_strategy_and_intent(1, 0, 2, {"first": None, "second": None, "third": None}, b, p)
    assert "team_adjustments" not in rec_base

    rec_team = calculate_strategy_and_intent(
        1, 0, 2, {"first": None, "second": None, "third": None}, b, p,
        team_strategy=team, flow_state=flow,
    )
    assert rec_team["team_adjustments"]["team_abbr"] == "NYM"
    assert rec_team["team_adjustments"]["active_triggers"] == ["LATE_CLOSE_DEFENSE"]

    engine = PitchingEngine(p, b, rng=random.Random(7), team_strategy=team, flow_state=flow)
    selection = select_pitch(
        engine.strategy,
        engine.arsenal,
        balls=0,
        strikes=2,
        rng=engine.rng,
        manager_override=ManagerOverrides(pitch_intent="STRIKE"),
    )
    assert selection.pitch_intent == "STRIKE"
    assert selection.target_intent.intended_zone_cat in ("SHADOW", "HEART")

    # Explicit pitch_intent takes precedence over manager_override
    selection_explicit = select_pitch(
        engine.strategy,
        engine.arsenal,
        balls=0,
        strikes=2,
        pitch_intent="WASTE",
        rng=engine.rng,
        manager_override=ManagerOverrides(pitch_intent="STRIKE"),
    )
    assert selection_explicit.pitch_intent == "WASTE"
    assert selection_explicit.target_intent.intended_zone_cat == "WASTE"

    delivery = engine.execute_pitch(
        balls=0,
        strikes=2,
        manager_override=ManagerOverrides(pitch_intent="STRIKE"),
    )
    assert delivery["strat_result"]["team_adjustments"]["team_abbr"] == "NYM"

