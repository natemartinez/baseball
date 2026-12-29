"""
Pitch animation contract and derivation.

The animation object is the single source of truth for pitch spin direction and
rate across the UI and game. It is derived from physical pitch fields unless an
explicit ``animation`` override is supplied on the pitch object.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

DEFAULT_SPIN_RPM = 2400.0
DEFAULT_SPIN_AXIS_DEG = 180.0
_MIN_BREAK_EPSILON = 1e-6

_CATEGORY_DEFAULT_AXIS_DEG = {
    'fastball': 180.0,
    'breaking': 0.0,
    'offspeed': 180.0,
    'off_speed': 180.0,
    'changeup': 180.0,
    'default': 180.0,
}


def _get(source: Any, *keys: str, default: Any = None) -> Any:
    if source is None:
        return default
    if isinstance(source, Mapping):
        for key in keys:
            value = source.get(key)
            if value is not None:
                return value
        return default
    for key in keys:
        if hasattr(source, key):
            value = getattr(source, key)
            if value is not None:
                return value
    return default


def _finite(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _normalize_axis_deg(value: float) -> float:
    normalized = round(float(value) % 360.0, 4)
    if normalized >= 360.0 or normalized == -0.0:
        normalized = 0.0
    return normalized


def _axis_from_override(override: Any) -> Optional[float]:
    if not isinstance(override, Mapping):
        return None
    deg = _finite(
        _get(override, 'spin_axis_deg', 'spinAxisDeg', 'axis_deg', 'angle_deg')
    )
    if deg is not None:
        return _normalize_axis_deg(deg)
    vector = _get(override, 'spin_axis', 'spinAxis', 'axis')
    if isinstance(vector, (list, tuple)) and len(vector) >= 2:
        x = _finite(vector[0])
        y = _finite(vector[1])
        if x is not None and y is not None and math.hypot(x, y) > _MIN_BREAK_EPSILON:
            return _normalize_axis_deg(math.degrees(math.atan2(y, x)))
    return None


def _category_default_axis(source: Any) -> float:
    category = str(_get(source, 'category', default='') or '').strip().lower()
    normalized = category.replace('-', '_').replace(' ', '')
    if 'break' in normalized:
        return _CATEGORY_DEFAULT_AXIS_DEG['breaking']
    if 'fast' in normalized:
        return _CATEGORY_DEFAULT_AXIS_DEG['fastball']
    if 'off' in normalized or 'change' in normalized:
        return _CATEGORY_DEFAULT_AXIS_DEG['offspeed']
    return _CATEGORY_DEFAULT_AXIS_DEG['default']


def _derive_axis_deg(source: Any, override: Any) -> float:
    override_deg = _axis_from_override(override)
    if override_deg is not None:
        return override_deg

    source_deg = _finite(
        _get(source, 'spin_axis_deg', 'spinAxisDeg', 'axis_deg')
    )
    if source_deg is not None:
        return _normalize_axis_deg(source_deg)

    hb = _finite(
        _get(
            source,
            'horizontal_break_in',
            'horizontalBreakInches',
            'horizontalBreakIn',
            'hb',
        )
    )
    ivb = _finite(
        _get(
            source,
            'induced_vertical_break_in',
            'inducedVerticalBreakInches',
            'inducedVerticalBreakIn',
            'ivb',
        )
    )
    if (
        hb is not None
        and ivb is not None
        and math.hypot(hb, ivb) > _MIN_BREAK_EPSILON
    ):
        # Break direction is Magnus force direction; spin axis is rotated +90°.
        return _normalize_axis_deg(math.degrees(math.atan2(ivb, hb) + math.pi / 2.0))

    return _category_default_axis(source)


def _derive_rate_rpm(source: Any, override: Any) -> float:
    for key in ('spin_rate_rpm', 'spinRateRpm', 'spin_rpm'):
        value = _finite(_get(override, key)) if isinstance(override, Mapping) else None
        if value is not None and value >= 0.0:
            return float(value)

    for key in (
        'spin_rpm',
        'spin_rate_rpm',
        'avg_spin_rpm',
        'avgSpinRpm',
        'spinRateRpm',
    ):
        value = _finite(_get(source, key))
        if value is not None and value >= 0.0:
            return float(value)

    return DEFAULT_SPIN_RPM


def _build_animation(source: Any, override: Any) -> Dict[str, Any]:
    axis_deg = _derive_axis_deg(source, override)
    rate_rpm = round(_derive_rate_rpm(source, override), 3)
    radians = math.radians(axis_deg)
    return {
        'spin_axis_deg': axis_deg,
        'spin_axis': [
            round(math.cos(radians), 6),
            round(math.sin(radians), 6),
            0.0,
        ],
        'spin_rate_rpm': rate_rpm,
        'angular_velocity_rad_s': round(rate_rpm * 2.0 * math.pi / 60.0, 6),
    }


def derive_pitch_animation(source: Any) -> Dict[str, Any]:
    """Builds the canonical pitch animation contract from a pitch source.

    ``source`` may be a mapping (seed/arsenal/payload dict) or an object such as
    the engine ``Pitch`` dataclass. An explicit ``animation`` mapping on source
    overrides matching fields; all outputs are normalized.
    """
    return _build_animation(source, _get(source, 'animation'))


def normalize_pitch_animation(
    animation: Any, fallback_source: Any = None
) -> Dict[str, Any]:
    """Normalizes an animation mapping, using fallback_source for missing fields."""
    if isinstance(animation, Mapping):
        return _build_animation(fallback_source, animation)
    return derive_pitch_animation(fallback_source)


__all__ = [
    'DEFAULT_SPIN_RPM',
    'DEFAULT_SPIN_AXIS_DEG',
    'derive_pitch_animation',
    'normalize_pitch_animation',
]
