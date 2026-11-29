import random

from backend.engine.game_engine.game_logic.game_flow import GameFlowState, ManagerOverrides
from backend.engine.models.team_strategy import (
    TeamAnalyticsProfile,
    TeamManagerProfile,
    TeamStrategyProfile,
)
from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy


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
