"""
Incremental O(1) Game Flow State, Manager Overrides & Trigger Effects.

Maintains constant-time per-team game flow counters (consecutive balls,
hard contact counts by pitch category, walks, and runs allowed this inning)
and emits immutable GameFlowState snapshots for pitching, batting, and
defensive alignment engines.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

HARD_CONTACT_EV_MPH = 95.0
COMMAND_DRIFT_BALL_THRESHOLD = 2
HARD_CONTACT_ALERT_THRESHOLD = 2
FASTBALL_HARD_CONTACT_THRESHOLD = 2
WALK_PRESSURE_THRESHOLD = 2
LATE_INNING_THRESHOLD = 7
CLOSE_GAME_RUN_DIFF = 2

_CANONICAL_PITCH_CATEGORIES: Dict[str, str] = {
    "FASTBALL": "Fastball",
    "BREAKING": "Breaking",
    "OFFSPEED": "OffSpeed",
    "OFF_SPEED": "OffSpeed",
}

FLOW_TRIGGER_EFFECTS: Dict[str, Dict[str, float]] = {
    "COMMAND_DRIFT": {
        "strike_zone_mult": 1.25,
        "chase_zone_mult": 0.75,
        "offspeed_mult": 0.90,
        "fastball_mult": 1.10,
        "batter_aggression_logit": -0.10,
    },
    "HARD_CONTACT_ALERT": {
        "strike_zone_mult": 0.90,
        "chase_zone_mult": 1.20,
        "offspeed_mult": 1.20,
        "fastball_mult": 0.90,
        "batter_aggression_logit": 0.10,
    },
    "FASTBALL_HARD_CONTACT": {
        "strike_zone_mult": 0.95,
        "chase_zone_mult": 1.15,
        "offspeed_mult": 1.25,
        "fastball_mult": 0.70,
        "batter_aggression_logit": 0.05,
    },
    "LATE_CLOSE_DEFENSE": {
        "strike_zone_mult": 1.05,
        "chase_zone_mult": 1.15,
        "offspeed_mult": 1.10,
        "fastball_mult": 1.00,
        "batter_aggression_logit": 0.00,
    },
    "TRAILING_AGGRESSION": {
        "strike_zone_mult": 1.10,
        "chase_zone_mult": 1.00,
        "offspeed_mult": 1.00,
        "fastball_mult": 1.05,
        "batter_aggression_logit": 0.15,
    },
    "WALK_PRESSURE": {
        "strike_zone_mult": 1.30,
        "chase_zone_mult": 0.70,
        "offspeed_mult": 0.90,
        "fastball_mult": 1.15,
        "batter_aggression_logit": -0.15,
    },
}


def _normalize_pitch_category(pitch_category: str) -> str:
    """Normalizes pitch category names to canonical keys used by strategy profiles."""
    cleaned = str(pitch_category).strip()
    return _CANONICAL_PITCH_CATEGORIES.get(cleaned.upper(), cleaned)


@dataclass(frozen=True)
class GameFlowState:
    """Immutable per-pitch game flow snapshot consumed by strategy engines."""

    score_diff: int
    inning: int
    outs: int
    is_late_close: bool
    consecutive_balls: int = 0
    recent_hard_contact: int = 0
    hard_contact_by_category: Dict[str, int] = field(default_factory=dict)
    runs_allowed_this_inning: int = 0
    last_pa_result: Optional[str] = None
    active_triggers: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ManagerOverrides:
    """Optional tactical overrides for pitch intent, batter approach, and defense."""

    pitch_intent: Optional[str] = None
    batter_approach: Optional[str] = None
    defense_alignment: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "ManagerOverrides":
        """Builds ManagerOverrides from a dictionary, ignoring missing fields."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            pitch_intent=data.get("pitch_intent"),
            batter_approach=data.get("batter_approach"),
            defense_alignment=data.get("defense_alignment"),
        )

    @classmethod
    def _coerce(cls, value: Optional[Any]) -> Optional["ManagerOverrides"]:
        """Normalizes None, dict, or ManagerOverrides-like objects to ManagerOverrides."""
        if value is None:
            return None
        if isinstance(value, cls):
            return value
        if isinstance(value, dict):
            return cls.from_dict(value)
        return cls(
            pitch_intent=getattr(value, "pitch_intent", None),
            batter_approach=getattr(value, "batter_approach", None),
            defense_alignment=getattr(value, "defense_alignment", None),
        )

    @classmethod
    def merge(
        cls, base: Optional[Any], override: Optional[Any]
    ) -> Optional["ManagerOverrides"]:
        """Merges two optional overrides field-by-field; override values take precedence."""
        base_obj = cls._coerce(base)
        override_obj = cls._coerce(override)
        if base_obj is None:
            return override_obj
        if override_obj is None:
            return base_obj
        return cls(
            pitch_intent=override_obj.pitch_intent or base_obj.pitch_intent,
            batter_approach=override_obj.batter_approach or base_obj.batter_approach,
            defense_alignment=override_obj.defense_alignment or base_obj.defense_alignment,
        )


class TeamFlowTracker:
    """Incremental O(1) tracker for per-half-inning pitching/contact flow state."""

    def __init__(self) -> None:
        self.consecutive_balls: int = 0
        self.recent_hard_contact: int = 0
        self.hard_contact_by_category: Dict[str, int] = {}
        self.recent_walks: int = 0
        self.runs_allowed_this_inning: int = 0
        self.last_pa_result: Optional[str] = None

    def record_pitch(
        self,
        pitch_result: str,
        exit_velocity_mph: Optional[float] = None,
        pa_ended: bool = False,
        pitch_category: Optional[str] = None,
    ) -> None:
        """Updates O(1) flow counters from a single resolved pitch."""
        result = str(pitch_result or "").strip().upper()

        if result == "BALL":
            self.consecutive_balls += 1
            if pa_ended:
                self.recent_walks += 1
        elif result in ("WALK", "BB"):
            self.recent_walks += 1
        elif result:
            self.consecutive_balls = 0

        if (
            result != "FOUL"
            and exit_velocity_mph is not None
            and float(exit_velocity_mph) >= HARD_CONTACT_EV_MPH
        ):
            self.recent_hard_contact += 1
            if pitch_category:
                category_key = _normalize_pitch_category(pitch_category)
                self.hard_contact_by_category[category_key] = (
                    self.hard_contact_by_category.get(category_key, 0) + 1
                )

        if pa_ended and result:
            self.last_pa_result = result

    def record_runs_allowed(self, runs: int) -> None:
        """Adds runs allowed in the current half-inning in O(1)."""
        if runs > 0:
            self.runs_allowed_this_inning += int(runs)

    def reset_inning(self) -> None:
        """Clears per-inning flow counters at half-inning transitions."""
        self.consecutive_balls = 0
        self.recent_hard_contact = 0
        self.hard_contact_by_category = {}
        self.recent_walks = 0
        self.runs_allowed_this_inning = 0

    def snapshot(self, score_diff: int, inning: int, outs: int) -> GameFlowState:
        """Builds an immutable GameFlowState snapshot in O(1) without list scans."""
        is_late_close = (
            inning >= LATE_INNING_THRESHOLD
            and abs(score_diff) <= CLOSE_GAME_RUN_DIFF
        )

        triggers = []
        if self.consecutive_balls >= COMMAND_DRIFT_BALL_THRESHOLD:
            triggers.append("COMMAND_DRIFT")
        if self.recent_hard_contact >= HARD_CONTACT_ALERT_THRESHOLD:
            triggers.append("HARD_CONTACT_ALERT")
        if (
            self.hard_contact_by_category.get("Fastball", 0)
            >= FASTBALL_HARD_CONTACT_THRESHOLD
        ):
            triggers.append("FASTBALL_HARD_CONTACT")
        if is_late_close:
            triggers.append("LATE_CLOSE_DEFENSE")
        if score_diff < 0:
            triggers.append("TRAILING_AGGRESSION")
        if self.recent_walks >= WALK_PRESSURE_THRESHOLD:
            triggers.append("WALK_PRESSURE")

        return GameFlowState(
            score_diff=score_diff,
            inning=inning,
            outs=outs,
            is_late_close=is_late_close,
            consecutive_balls=self.consecutive_balls,
            recent_hard_contact=self.recent_hard_contact,
            hard_contact_by_category=dict(self.hard_contact_by_category),
            runs_allowed_this_inning=self.runs_allowed_this_inning,
            last_pa_result=self.last_pa_result,
            active_triggers=tuple(triggers),
        )
