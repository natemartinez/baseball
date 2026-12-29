"""Shared break-power resolution for the analytical pitch path and pitch shape.

Mirrors the frontend pitch-trail family table:
- Sweeper: 3.0 (late lateral snap)
- Slider / Slurve / Gyro / Curve / Knuckle Curve: 2.6
- Everything else: 2.0 (classic quadratic)
"""

import math
from typing import Any, Dict, Optional

DEFAULT_BREAK_POWER = 2.0
MIN_BREAK_POWER = 2.0
MAX_BREAK_POWER = 4.0
SWEEPER_BREAK_POWER = 3.0
BREAKING_BALL_BREAK_POWER = 2.6


def normalize_break_power(value: Any, default: float = DEFAULT_BREAK_POWER) -> float:
    """Returns a finite break power clamped to [2.0, 4.0]."""
    try:
        if value is None or isinstance(value, bool):
            return default
        power = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(power):
        return default
    return max(MIN_BREAK_POWER, min(MAX_BREAK_POWER, power))


def resolve_break_power(pitch_name: Optional[str], category: Optional[str] = None) -> float:
    """Resolves break power from pitch naming, matching the frontend family table."""
    name = str(pitch_name or "").lower()
    category_key = str(category or "").lower()

    if "knuckle" in name:
        return BREAKING_BALL_BREAK_POWER
    if "sweep" in name:
        return SWEEPER_BREAK_POWER
    if any(token in name for token in ("slider", "slurve", "gyro")):
        return BREAKING_BALL_BREAK_POWER
    if any(token in name for token in ("curve", "hook", "bend")):
        return BREAKING_BALL_BREAK_POWER
    if "breaking" in category_key:
        return BREAKING_BALL_BREAK_POWER
    return DEFAULT_BREAK_POWER


def delivery_break_power(delivery: Optional[Dict[str, Any]]) -> float:
    """Reads an explicit delivery override, then falls back to pitch identity."""
    if not isinstance(delivery, dict):
        return DEFAULT_BREAK_POWER
    for key in ("break_power", "breakPower"):
        if key in delivery and delivery.get(key) is not None:
            return normalize_break_power(delivery.get(key))
    name = delivery.get("selected_pitch") or delivery.get("pitch_name") or ""
    category = delivery.get("pitch_category") or ""
    return resolve_break_power(str(name), str(category))
