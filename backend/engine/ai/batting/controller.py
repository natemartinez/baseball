"""
AI batter controller adapting ``BatterStrategy`` and ``CpuSwingPlanner`` to
the orchestration ``BatterController`` protocol.
"""

from __future__ import annotations

import random
from typing import Any, Dict, Optional, Sequence

from backend.engine.batting_engine.bat import Bat, SwingInput
from backend.engine.batting_engine.batter_info import InGameBatterRatings
from backend.engine.batting_engine.contact import derive_fielding_rng
from backend.engine.game_engine.orchestration.controllers import (
    BatterReaction,
    BatterReactionContext,
    VALID_APPROACHES,
)

from .swing_decision.strategy import BatterStrategy, _extract_override_approach
from .swing_planner import CpuSwingPlanner


class AIBatterController:
    """Default controller: adapts ``BatterStrategy`` to the controller protocol."""

    def __init__(self, rng: Optional[random.Random] = None):
        self.rng = rng or random

    def decide(
        self,
        *,
        delivery: Dict[str, Any],
        ratings: InGameBatterRatings,
        actual_zone_name: str,
        balls: int,
        strikes: int,
        approach: str = 'AUTO',
        pitch_sequence: Optional[Sequence[Dict[str, Any]]] = None,
        outs: int = 0,
        runners: Sequence[bool] = (False, False, False),
        score_diff: int = 0,
        inning: int = 1,
        pitcher_ratings: Optional[Dict[str, Any]] = None,
        team_strategy: Optional[Any] = None,
        flow_state: Optional[Any] = None,
        manager_override: Optional[Any] = None,
    ) -> BatterReaction:
        normalized_approach = (approach or 'AUTO').upper()
        if normalized_approach not in VALID_APPROACHES:
            normalized_approach = 'AUTO'
        override_approach = _extract_override_approach(manager_override)
        effective_approach = (
            override_approach
            if override_approach in VALID_APPROACHES
            else normalized_approach
        )

        strategy = BatterStrategy(ratings, rng=self.rng)
        evaluation = strategy.evaluate_swing(
            delivery,
            actual_zone_name=actual_zone_name,
            balls=balls,
            strikes=strikes,
            approach_mode=effective_approach,
            pitch_sequence=pitch_sequence,
            outs=outs,
            runners=runners,
            score_diff=score_diff,
            inning=inning,
            pitcher_ratings=pitcher_ratings,
            team_strategy=team_strategy,
            flow_state=flow_state,
            manager_override=manager_override,
        )
        pitcher_hand = 'R'
        if isinstance(pitcher_ratings, dict) and pitcher_ratings.get('handedness'):
            pitcher_hand = str(pitcher_ratings['handedness'])

        swing_input: Optional[SwingInput] = None
        if evaluation.will_swing:
            bat = Bat.from_ratings(ratings)
            swing_rng = derive_fielding_rng(self.rng)
            swing_input = CpuSwingPlanner(ratings, bat, rng=swing_rng).plan_swing(
                delivery,
                actual_zone_name=actual_zone_name,
                balls=balls,
                strikes=strikes,
                approach_mode=effective_approach,
                pitcher_hand=pitcher_hand,
            )

        return BatterReaction(
            decision='SWING' if evaluation.will_swing else 'TAKE',
            approach=effective_approach,
            source='AI',
            swing_probability=round(evaluation.probability, 3),
            decision_factors=evaluation.to_dict(),
            swing_input=swing_input,
        )

    def choose_reaction(
        self, context: BatterReactionContext
    ) -> Optional[BatterReaction]:
        return self.decide(
            delivery=context.delivery,
            ratings=context.ratings,
            actual_zone_name=context.zone_name,
            balls=context.balls,
            strikes=context.strikes,
            approach=context.approach,
            pitch_sequence=context.pitch_sequence,
            outs=context.outs,
            runners=context.runners,
            score_diff=context.score_diff,
            inning=context.inning,
            pitcher_ratings=context.pitcher_ratings,
            team_strategy=context.team_strategy,
            flow_state=context.flow_state,
            manager_override=context.manager_override,
        )
