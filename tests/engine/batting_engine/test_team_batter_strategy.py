import random

from backend.engine.batting_engine.swing_decision.strategy import BatterStrategy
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
