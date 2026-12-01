"""
Batter controllers for the pitch-flow orchestrator.

A controller turns a plate-crossing context into a SWING/TAKE reaction. The
default AI adapter preserves the exact RNG sequence used by the batting engine,
while a future user-controlled adapter can return ``None`` to pause the flow at
``AWAITING_REACTION``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, Optional, Protocol, Sequence, Tuple

try:
    from ...batting_engine.batter_strategy import BatterStrategy, _extract_override_approach
    from ...batting_engine.batters import InGameBatterRatings
    from ...batting_engine.contact import derive_fielding_rng
except ImportError:  # direct script execution from backend/engine
    from batting_engine.batter_strategy import BatterStrategy, _extract_override_approach
    from batting_engine.batters import InGameBatterRatings
    from batting_engine.contact import derive_fielding_rng

if TYPE_CHECKING:
    from ...batting_engine.bat import SwingInput

VALID_DECISIONS = ('SWING', 'TAKE')
VALID_APPROACHES = ('AUTO', 'AGGRESSIVE', 'PATIENT', 'CONTACT')


@dataclass(frozen=True)
class BatterReactionContext:
    """Everything a controller needs to choose a reaction for one pitch."""

    batter_id: Any
    batter_name: str
    balls: int
    strikes: int
    outs: int
    runners: Tuple[bool, bool, bool]
    situation: str
    delivery: Dict[str, Any]
    zone_name: str
    zone_category: str
    is_strike: bool
    ratings: InGameBatterRatings
    approach: str = 'AUTO'
    pitch_sequence: Tuple[Dict[str, Any], ...] = ()
    pitcher_ratings: Dict[str, Any] = field(default_factory=dict)
    score_diff: int = 0
    inning: int = 1
    team_strategy: Optional[Any] = None
    flow_state: Optional[Any] = None
    manager_override: Optional[Any] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'batter_id': self.batter_id,
            'batter_name': self.batter_name,
            'balls': self.balls,
            'strikes': self.strikes,
            'outs': self.outs,
            'runners': list(self.runners),
            'situation': self.situation,
            'delivery': dict(self.delivery),
            'zone_name': self.zone_name,
            'zone_category': self.zone_category,
            'is_strike': self.is_strike,
            'ratings': self.ratings.to_dict(),
            'approach': self.approach,
            'pitch_sequence': [dict(pitch) for pitch in self.pitch_sequence],
            'pitcher_ratings': dict(self.pitcher_ratings),
            'score_diff': self.score_diff,
            'inning': self.inning,
        }


@dataclass(frozen=True)
class BatterReaction:
    """A locked SWING/TAKE decision."""

    decision: str
    approach: str = 'AUTO'
    source: str = 'AI'
    swing_probability: Optional[float] = None
    decision_factors: Optional[Dict[str, Any]] = None
    swing_input: Optional[SwingInput] = None

    @classmethod
    def explicit(cls, decision: str, approach: str = 'AUTO') -> 'BatterReaction':
        probability = 1.0 if decision == 'SWING' else 0.0
        return cls(
            decision=decision,
            approach=approach,
            source='USER',
            swing_probability=probability,
        )


class BatterController(Protocol):
    def choose_reaction(
        self, context: BatterReactionContext
    ) -> Optional[BatterReaction]:
        ...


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
            try:
                from ...batting_engine.ai_swing import CpuSwingPlanner
                from ...batting_engine.bat import Bat
            except ImportError:
                from batting_engine.ai_swing import CpuSwingPlanner
                from batting_engine.bat import Bat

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
