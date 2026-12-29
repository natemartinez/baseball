"""
Batter controller contracts for the pitch-flow orchestrator.

Defines the reaction context, locked SWING/TAKE reaction payload, and the
``BatterController`` protocol shared by human and AI controllers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, Optional, Protocol, Tuple

if TYPE_CHECKING:
    from ...batting_engine.bat import SwingInput
    from ...batting_engine.batters import InGameBatterRatings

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
