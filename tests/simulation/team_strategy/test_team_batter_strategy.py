import random

from backend.engine.ai.batting.swing_decision.strategy import BatterStrategy
from backend.engine.game_engine.game_logic.game_flow import GameFlowState, ManagerOverrides
from backend.engine.models.team_strategy import (
    TeamAnalyticsProfile,
    TeamManagerProfile,
    TeamStrategyProfile,
)


def test_none_team_strategy_preserves_exact_swing_probability_and_rng():
    delivery = {"realized_zone_cat": "SHADOW", "is_strike": False, "nominal_zone": "lower-away", "velocity_mph": 94.0}
    b1 = BatterStrategy({"vision": 70.0, "power": 75.0}, rng=random.Random(7))
    b2 = BatterStrategy({"vision": 70.0, "power": 75.0}, rng=random.Random(7))
    ev1 = b1.evaluate_swing(delivery, balls=1, strikes=1)
    ev2 = b2.evaluate_swing(delivery, balls=1, strikes=1, team_strategy=None, flow_state=None)
    assert ev1.probability == ev2.probability
    assert ev1.will_swing == ev2.will_swing


def test_patient_team_strategy_lowers_chase_swing_prob_and_override_changes_approach():
    delivery = {"realized_zone_cat": "CHASE", "is_strike": False, "nominal_zone": "chase-away", "velocity_mph": 85.0}
    patient_team = TeamStrategyProfile(
        team_abbr="NYY",
        team_name="New York Yankees",
        philosophy_label="Plate Discipline",
        analytics=TeamAnalyticsProfile(plate_patience_logit=-0.45),
        manager=TeamManagerProfile(aggression_when_behind=1.1),
    )
    flow = GameFlowState(
        score_diff=0, inning=4, outs=1, is_late_close=False,
        consecutive_balls=2, recent_hard_contact=0,
        hard_contact_by_category={}, runs_allowed_this_inning=0,
        last_pa_result=None, active_triggers=("COMMAND_DRIFT",),
    )
    b = BatterStrategy({"vision": 65.0, "power": 70.0}, rng=random.Random(7))
    neutral_ev = b.evaluate_swing(delivery, balls=2, strikes=0)
    patient_ev = b.evaluate_swing(delivery, balls=2, strikes=0, team_strategy=patient_team, flow_state=flow)
    override_ev = b.evaluate_swing(
        delivery, balls=2, strikes=0, team_strategy=patient_team,
        manager_override=ManagerOverrides(batter_approach="AGGRESSIVE"),
    )

    assert patient_ev.probability < neutral_ev.probability
    assert "team_flow" in patient_ev.factors
    assert override_ev.probability > patient_ev.probability


def test_team_flow_clamping_trailing_nudge_and_dict_override():
    delivery = {"realized_zone_cat": "SHADOW", "is_strike": False, "nominal_zone": "lower-away", "velocity_mph": 92.0}
    extreme_patient = TeamStrategyProfile(
        team_abbr="TST",
        team_name="Test Team",
        philosophy_label="Extreme Patience",
        analytics=TeamAnalyticsProfile(plate_patience_logit=-1.5),
        manager=TeamManagerProfile(aggression_when_behind=1.2),
    )
    flow_pressure = GameFlowState(
        score_diff=-2, inning=8, outs=1, is_late_close=True,
        consecutive_balls=2, recent_hard_contact=0,
        hard_contact_by_category={}, runs_allowed_this_inning=0,
        last_pa_result=None, active_triggers=("COMMAND_DRIFT", "WALK_PRESSURE"),
    )
    b = BatterStrategy({"vision": 65.0, "power": 70.0}, rng=random.Random(11))
    clamped_ev = b.evaluate_swing(
        delivery, balls=1, strikes=1, team_strategy=extreme_patient, flow_state=flow_pressure, score_diff=-2, inning=8
    )
    assert clamped_ev.factors["team_flow"] == -0.8

    trailing_team = TeamStrategyProfile(
        team_abbr="AGG",
        team_name="Trailing Team",
        philosophy_label="Aggressive",
        analytics=TeamAnalyticsProfile(plate_patience_logit=0.0),
        manager=TeamManagerProfile(aggression_when_behind=1.5),
    )
    tied_ev = b.evaluate_swing(delivery, balls=1, strikes=1, score_diff=0, team_strategy=trailing_team)
    behind_ev = b.evaluate_swing(delivery, balls=1, strikes=1, score_diff=-2, team_strategy=trailing_team)
    assert behind_ev.factors["team_flow"] > tied_ev.factors["team_flow"]

    dict_override_ev = b.evaluate_swing(
        delivery, balls=1, strikes=1, approach_mode="PATIENT",
        manager_override={"batter_approach": "AGGRESSIVE"},
    )
    empty_override_ev = b.evaluate_swing(
        delivery, balls=1, strikes=1, approach_mode="PATIENT",
        manager_override={"batter_approach": "   "},
    )
    assert "team_flow" not in dict_override_ev.factors
    assert dict_override_ev.factors["approach"] > empty_override_ev.factors["approach"]


def test_orchestrator_wires_team_strategy_flow_and_manager_override():
    from backend.engine.game_engine.orchestration.pitch_orchestrator import PitchFlowOrchestrator
    from backend.engine.models.player import Player

    pitcher = Player(id=1, name="Pitcher", ratings={"control": 80, "stamina": 80, "velocity": 94, "break": 80})
    batter = Player(id=2, name="Batter", ratings={"contact": 80, "power": 80, "discipline": 75})
    batting_team = TeamStrategyProfile(
        team_abbr="NYY",
        team_name="New York Yankees",
        philosophy_label="Plate Discipline",
        analytics=TeamAnalyticsProfile(plate_patience_logit=-0.4),
    )
    defending_team = TeamStrategyProfile(
        team_abbr="NYM",
        team_name="New York Mets",
        philosophy_label="Command",
        analytics=TeamAnalyticsProfile(pitch_category_multipliers={"Fastball": 1.2, "Breaking": 0.9, "OffSpeed": 0.9}),
    )
    batting_flow = GameFlowState(
        score_diff=0, inning=3, outs=1, is_late_close=False,
        active_triggers=("COMMAND_DRIFT",),
    )
    defending_flow = GameFlowState(
        score_diff=0, inning=3, outs=1, is_late_close=False,
        active_triggers=("LATE_CLOSE_DEFENSE",),
    )

    orch = PitchFlowOrchestrator(rng=random.Random(42))
    started = orch.start_pitch(
        pitcher=pitcher,
        batter=batter,
        balls=1,
        strikes=0,
        outs=1,
        runners=(False, False, False),
        situation="EMPTY_NEUTRAL",
        pitch_count=12,
        defending_strategy=defending_team,
        batting_strategy=batting_team,
        defending_flow=defending_flow,
        batting_flow=batting_flow,
        manager_override=ManagerOverrides(batter_approach="PATIENT"),
    )
    assert started["pending"].team_strategy is batting_team
    assert started["pending"].flow_state is batting_flow
    assert started["pending"].manager_override == ManagerOverrides(batter_approach="PATIENT")
    assert "team_adjustments" in started["delivery"]["strat_result"]

    resolved = orch.resolve_pitch(manager_override=ManagerOverrides(batter_approach="AGGRESSIVE"))
    assert resolved["reaction"].approach == "AGGRESSIVE"
    assert "team_flow" in resolved["reaction"].decision_factors["factors"]


def test_invalid_override_batter_approach_falls_back_without_rng_drift():
    from backend.engine.ai.batting import AIBatterController

    delivery = {"realized_zone_cat": "SHADOW", "is_strike": False, "nominal_zone": "lower-away", "velocity_mph": 92.0}
    ratings = BatterStrategy({"vision": 68.0, "power": 72.0}).ratings

    c_valid = AIBatterController(rng=random.Random(123))
    c_invalid = AIBatterController(rng=random.Random(123))

    expected = c_valid.decide(
        delivery=delivery,
        ratings=ratings,
        actual_zone_name="lower-away",
        balls=1,
        strikes=1,
        approach="PATIENT",
        manager_override=None,
    )
    actual = c_invalid.decide(
        delivery=delivery,
        ratings=ratings,
        actual_zone_name="lower-away",
        balls=1,
        strikes=1,
        approach="PATIENT",
        manager_override={"batter_approach": "BUNT"},
    )

    assert actual.approach == "PATIENT"
    assert actual.swing_probability == expected.swing_probability
    assert actual.decision == expected.decision
    assert c_invalid.rng.getstate() == c_valid.rng.getstate()


def test_patient_team_strategy_targets_out_of_zone_without_suppressing_heart():
    nyy = TeamStrategyProfile(
        team_abbr="NYY",
        team_name="New York Yankees",
        philosophy_label="Plate Discipline",
        analytics=TeamAnalyticsProfile(plate_patience_logit=-0.25),
    )
    heart_fb = {
        "realized_zone_cat": "HEART",
        "is_strike": True,
        "nominal_zone": "heart",
        "pitch_category": "Fastball",
        "velocity_mph": 94.0,
    }
    chase_sl = {
        "realized_zone_cat": "CHASE",
        "is_strike": False,
        "nominal_zone": "chase-away",
        "pitch_category": "Breaking",
        "velocity_mph": 85.0,
    }
    b = BatterStrategy({"vision": 60.0, "power": 70.0}, rng=random.Random(7))

    neutral_heart = b.evaluate_swing(heart_fb, balls=1, strikes=1)
    nyy_heart = b.evaluate_swing(heart_fb, balls=1, strikes=1, team_strategy=nyy)
    neutral_chase = b.evaluate_swing(chase_sl, balls=1, strikes=1)
    nyy_chase = b.evaluate_swing(chase_sl, balls=1, strikes=1, team_strategy=nyy)

    assert nyy_heart.probability == neutral_heart.probability
    assert neutral_chase.probability - nyy_chase.probability >= 0.04
