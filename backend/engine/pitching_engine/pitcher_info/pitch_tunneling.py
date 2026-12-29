"""Shared deterministic pitch-tunneling detection and star-scaled bonus math."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

TUNNEL_COMMAND_BONUS = 4.0
TUNNEL_EFFECTIVENESS_BONUS = 6.0


def _sequence_pitch_name(entry: Any) -> Optional[str]:
    if entry is None:
        return None
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        value = (
            entry.get('selected_pitch')
            or entry.get('pitch_name')
            or entry.get('name')
        )
        return str(value) if value is not None else None
    value = getattr(entry, 'name', None)
    return str(value) if value is not None else None


def _pitch_id(pitch_obj: Any, fallback_name: Optional[str]) -> Optional[str]:
    if isinstance(pitch_obj, dict):
        value = pitch_obj.get('id') or fallback_name
        return str(value) if value is not None else None
    if pitch_obj is not None:
        value = getattr(pitch_obj, 'id', None) or fallback_name
        return str(value) if value is not None else None
    return fallback_name


def _tunnel_partners_for(cur_pitch_obj: Any, explicit: Optional[Iterable[str]]) -> List[str]:
    if explicit is not None:
        return [str(partner) for partner in explicit if partner is not None]
    if isinstance(cur_pitch_obj, dict):
        raw = cur_pitch_obj.get('tunnel_partners') or []
    else:
        raw = getattr(cur_pitch_obj, 'tunnel_partners', None) or []
    return [str(partner) for partner in raw if partner is not None]


def resolve_previous_pitch_name(
    pitch_sequence: Optional[Iterable[Any]],
    current_pitch_name: Optional[str],
) -> Optional[str]:
    names = [
        name
        for name in (_sequence_pitch_name(entry) for entry in (pitch_sequence or []))
        if name
    ]
    if not names:
        return None
    if current_pitch_name and len(names) >= 2 and names[-1] == current_pitch_name:
        return names[-2]
    if not current_pitch_name or names[-1] != current_pitch_name:
        return names[-1]
    return None


def detect_pitch_tunneling(
    current_pitch_name: Optional[str],
    pitch_sequence: Optional[Iterable[Any]] = None,
    current_pitch_obj: Any = None,
    tunnel_partners: Optional[Iterable[str]] = None,
    pitch_lookup: Optional[Callable[[str], Any]] = None,
) -> Dict[str, Any]:
    partners = _tunnel_partners_for(current_pitch_obj, tunnel_partners)
    previous_name = resolve_previous_pitch_name(pitch_sequence, current_pitch_name)
    previous_obj = None
    if previous_name and callable(pitch_lookup):
        try:
            previous_obj = pitch_lookup(previous_name)
        except Exception:
            previous_obj = None
    previous_id = _pitch_id(previous_obj, previous_name)
    is_tunneled = bool(
        previous_id
        and (
            previous_id in partners
            or (previous_name and previous_name in partners)
        )
    )
    return {
        'is_tunneled': is_tunneled,
        'previous_pitch_id': previous_id,
        'previous_pitch_name': previous_name,
        'tunnel_partners': partners,
    }


def tunnel_strength_from_effectiveness(effectiveness: Optional[float]) -> float:
    if effectiveness is None:
        return 0.0
    try:
        value = float(effectiveness)
    except (TypeError, ValueError):
        return 0.0
    return max(-1.0, min(1.0, (value - 80.0) / 20.0))


def resolve_tunnel_bonuses(
    is_tunneled: bool, pitch_effectiveness: Optional[float]
) -> Dict[str, float]:
    if not is_tunneled or pitch_effectiveness is None:
        return {
            'tunnel_strength': 0.0,
            'tunnel_command_bonus': 0.0,
            'tunnel_effectiveness_bonus': 0.0,
        }
    strength = tunnel_strength_from_effectiveness(pitch_effectiveness)
    return {
        'tunnel_strength': round(strength, 4),
        'tunnel_command_bonus': round(strength * TUNNEL_COMMAND_BONUS, 3),
        'tunnel_effectiveness_bonus': round(
            strength * TUNNEL_EFFECTIVENESS_BONUS, 3
        ),
    }


__all__ = [
    'TUNNEL_COMMAND_BONUS',
    'TUNNEL_EFFECTIVENESS_BONUS',
    'detect_pitch_tunneling',
    'resolve_previous_pitch_name',
    'tunnel_strength_from_effectiveness',
    'resolve_tunnel_bonuses',
]
