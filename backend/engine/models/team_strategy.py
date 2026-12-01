"""
Team Strategy Domain Models & Loader.

Defines immutable, type-safe team analytics and manager philosophy profiles
used across pitching, batting, and defensive alignment engines, along with
neutral fallbacks and JSON loading helpers.
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_PITCH_CATEGORY_MULTIPLIERS: Dict[str, float] = {
    "Fastball": 1.0,
    "Breaking": 1.0,
    "OffSpeed": 1.0,
}

DEFAULT_ZONE_TYPE_MULTIPLIERS: Dict[str, float] = {
    "HOT_ZONE": 1.0,
    "COLD_ZONE": 1.0,
    "CHASE_ZONE": 1.0,
    "NEUTRAL_ZONE": 1.0,
}

DEFAULT_TEAM_STRATEGIES_PATH: Path = (
    Path(__file__).resolve().parents[2] / "database" / "team_strategies.json"
)


def _float_or_default(data: Dict[str, Any], key: str, default: float) -> float:
    """Returns a float value for key from data, falling back to default when missing or None."""
    value = data.get(key, default)
    if value is None:
        return default
    return float(value)


def _merge_float_dict(
    defaults: Dict[str, float], overrides: Any
) -> Dict[str, float]:
    """Merges a sparse float mapping on top of explicit neutral defaults."""
    merged = dict(defaults)
    if not isinstance(overrides, dict):
        return merged
    for key, value in overrides.items():
        if value is not None:
            merged[str(key)] = float(value)
    return merged


@dataclass(frozen=True)
class TeamAnalyticsProfile:
    """Quantitative tendencies for pitch mix, zone targeting, plate discipline, and shifts."""

    pitch_category_multipliers: Dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_PITCH_CATEGORY_MULTIPLIERS)
    )
    zone_type_multipliers: Dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_ZONE_TYPE_MULTIPLIERS)
    )
    platoon_strictness: float = 1.0
    chase_aggression: float = 1.0
    plate_patience_logit: float = 0.0
    shift_aggressiveness: float = 0.5
    baserunning_aggression: float = 1.0

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "TeamAnalyticsProfile":
        """Builds a TeamAnalyticsProfile from a potentially sparse dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            pitch_category_multipliers=_merge_float_dict(
                DEFAULT_PITCH_CATEGORY_MULTIPLIERS,
                data.get("pitch_category_multipliers"),
            ),
            zone_type_multipliers=_merge_float_dict(
                DEFAULT_ZONE_TYPE_MULTIPLIERS,
                data.get("zone_type_multipliers"),
            ),
            platoon_strictness=_float_or_default(data, "platoon_strictness", 1.0),
            chase_aggression=_float_or_default(data, "chase_aggression", 1.0),
            plate_patience_logit=_float_or_default(data, "plate_patience_logit", 0.0),
            shift_aggressiveness=_float_or_default(data, "shift_aggressiveness", 0.5),
            baserunning_aggression=_float_or_default(
                data, "baserunning_aggression", 1.0
            ),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes this analytics profile into a plain dictionary."""
        return {
            "pitch_category_multipliers": dict(self.pitch_category_multipliers),
            "zone_type_multipliers": dict(self.zone_type_multipliers),
            "platoon_strictness": self.platoon_strictness,
            "chase_aggression": self.chase_aggression,
            "plate_patience_logit": self.plate_patience_logit,
            "shift_aggressiveness": self.shift_aggressiveness,
            "baserunning_aggression": self.baserunning_aggression,
        }


@dataclass(frozen=True)
class TeamManagerProfile:
    """In-game managerial tendencies for situational adaptation and defensive alignment."""

    aggression_when_behind: float = 1.0
    momentum_sensitivity: float = 0.5
    infield_in_bias: float = 0.5
    no_doubles_bias: float = 0.5

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "TeamManagerProfile":
        """Builds a TeamManagerProfile from a potentially sparse dictionary."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            aggression_when_behind=_float_or_default(
                data, "aggression_when_behind", 1.0
            ),
            momentum_sensitivity=_float_or_default(data, "momentum_sensitivity", 0.5),
            infield_in_bias=_float_or_default(data, "infield_in_bias", 0.5),
            no_doubles_bias=_float_or_default(data, "no_doubles_bias", 0.5),
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes this manager profile into a plain dictionary."""
        return {
            "aggression_when_behind": self.aggression_when_behind,
            "momentum_sensitivity": self.momentum_sensitivity,
            "infield_in_bias": self.infield_in_bias,
            "no_doubles_bias": self.no_doubles_bias,
        }


@dataclass(frozen=True)
class TeamStrategyProfile:
    """Authoritative team-level analytics and manager philosophy profile."""

    team_abbr: str
    team_name: str
    philosophy_label: str = "Balanced"
    analytics: TeamAnalyticsProfile = field(default_factory=TeamAnalyticsProfile)
    manager: TeamManagerProfile = field(default_factory=TeamManagerProfile)
    team_id: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "TeamStrategyProfile":
        """Builds a TeamStrategyProfile from a dictionary, merging neutral defaults."""
        if not isinstance(data, dict):
            return NEUTRAL_TEAM_STRATEGY
        raw_team_id = data.get("team_id")
        team_id = int(raw_team_id) if raw_team_id is not None else None
        team_abbr = str(data.get("team_abbr") or "").strip().upper()
        team_name = str(data.get("team_name") or "").strip()
        philosophy_label = str(data.get("philosophy_label") or "Balanced").strip()
        return cls(
            team_abbr=team_abbr,
            team_name=team_name,
            philosophy_label=philosophy_label,
            analytics=TeamAnalyticsProfile.from_dict(data.get("analytics")),
            manager=TeamManagerProfile.from_dict(data.get("manager")),
            team_id=team_id,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes this team strategy profile into a plain dictionary."""
        return {
            "team_id": self.team_id,
            "team_abbr": self.team_abbr,
            "team_name": self.team_name,
            "philosophy_label": self.philosophy_label,
            "analytics": self.analytics.to_dict(),
            "manager": self.manager.to_dict(),
        }


NEUTRAL_TEAM_STRATEGY = TeamStrategyProfile(
    team_abbr="NEUTRAL",
    team_name="Neutral",
    philosophy_label="Balanced",
    analytics=TeamAnalyticsProfile(),
    manager=TeamManagerProfile(),
    team_id=None,
)


def _extract_raw_entries(payload: Any) -> list[Dict[str, Any]]:
    """Normalizes supported JSON container layouts into a list of raw team dicts."""
    entries: list[Dict[str, Any]] = []
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict):
                entries.append(item)
        return entries

    if not isinstance(payload, dict):
        return entries

    raw_teams = payload.get("teams")
    mapping = raw_teams if isinstance(raw_teams, dict) else payload
    for key, value in mapping.items():
        if not isinstance(value, dict):
            continue
        entry = dict(value)
        if not entry.get("team_abbr"):
            entry["team_abbr"] = str(key)
        entries.append(entry)
    return entries


def load_team_strategies(
    path: Optional[Path] = None,
) -> Dict[str, TeamStrategyProfile]:
    """
    Loads team strategy profiles from JSON, keyed by uppercase team_abbr
    and lowercase team_name.
    """
    target_path = Path(path) if path is not None else DEFAULT_TEAM_STRATEGIES_PATH
    if not target_path.exists():
        return {}

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}

    strategies: Dict[str, TeamStrategyProfile] = {}
    for entry in _extract_raw_entries(payload):
        profile = TeamStrategyProfile.from_dict(entry)
        if profile.team_abbr:
            strategies[profile.team_abbr.upper()] = profile
        if profile.team_name:
            strategies[profile.team_name.lower()] = profile
    return strategies
