"""
Pitcher Arsenal Payload Serialization.

Builds standardized arsenal payloads with Statcast and display metadata
for client pitch selection chips and recommendations.
"""

from typing import Any, Dict, List, Optional

from backend.engine.pitching_engine.pitcher_info.pitch_animation import (
    derive_pitch_animation,
)

DEFAULT_ARSENAL_PAYLOAD: List[Dict[str, Any]] = [
    {
        'id': '4SFB',
        'name': '4-Seam Fastball',
        'category': 'FASTBALL',
        'velocity_mph': 97.4,
        'velocity_min_mph': 95.4,
        'velocity_max_mph': 99.4,
        'velocity_display': '95–99 mph',
        'spin_rpm': 2480,
        'spin_axis_deg': 210.0,
        'horizontal_break_in': -7.5,
        'induced_vertical_break_in': 16.0,
        'break_rating': 90,
        'control_rating': 84,
        'command': 84.0,
        'max_radius_inches': 3.0,
        'sigma': 0.10,
        'tunnel_partners': ['SWP', 'KC'],
        'statcast': {
            'whiff_pct': 25.0,
            'chase_pct': 24.2,
            'gb_pct': 34.0,
            'stuff_plus': 118,
            'zone_pct': 56.0,
            'run_value': -4,
        },
    },
    {
        'id': 'SWP',
        'name': 'Spin Monster Sweeper',
        'category': 'BREAKING',
        'velocity_mph': 82.5,
        'velocity_min_mph': 80.0,
        'velocity_max_mph': 84.0,
        'velocity_display': '80–84 mph',
        'spin_rpm': 2980,
        'spin_axis_deg': 85.0,
        'horizontal_break_in': 17.5,
        'induced_vertical_break_in': 3.0,
        'break_rating': 99,
        'control_rating': 80,
        'command': 80.0,
        'max_radius_inches': 3.0,
        'sigma': 0.10,
        'tunnel_partners': ['4SFB', 'SI'],
        'statcast': {
            'whiff_pct': 44.5,
            'chase_pct': 36.5,
            'gb_pct': 42.0,
            'stuff_plus': 135,
            'zone_pct': 42.0,
            'run_value': -12,
        },
    },
    {
        'id': 'SI',
        'name': 'Power Sinker',
        'category': 'FASTBALL',
        'velocity_mph': 95.8,
        'velocity_min_mph': 93.8,
        'velocity_max_mph': 97.8,
        'velocity_display': '94–98 mph',
        'spin_rpm': 2310,
        'spin_axis_deg': 235.0,
        'horizontal_break_in': -14.0,
        'induced_vertical_break_in': 6.0,
        'break_rating': 88,
        'control_rating': 85,
        'command': 85.0,
        'max_radius_inches': 3.0,
        'sigma': 0.10,
        'tunnel_partners': ['SWP', 'KC'],
        'statcast': {
            'whiff_pct': 14.0,
            'chase_pct': 28.0,
            'gb_pct': 57.0,
            'stuff_plus': 112,
            'zone_pct': 58.0,
            'run_value': -7,
        },
    },
    {
        'id': 'KC',
        'name': 'Spike Curveball',
        'category': 'BREAKING',
        'velocity_mph': 81.2,
        'velocity_min_mph': 79.2,
        'velocity_max_mph': 83.2,
        'velocity_display': '79–83 mph',
        'spin_rpm': 2840,
        'spin_axis_deg': 30.0,
        'horizontal_break_in': -8.0,
        'induced_vertical_break_in': -12.0,
        'break_rating': 94,
        'control_rating': 78,
        'command': 78.0,
        'max_radius_inches': 4.0,
        'sigma': 0.133,
        'tunnel_partners': ['4SFB', 'SI'],
        'statcast': {
            'whiff_pct': 38.0,
            'chase_pct': 33.0,
            'gb_pct': 48.0,
            'stuff_plus': 122,
            'zone_pct': 46.0,
            'run_value': -6,
        },
    },
]


def _build_menu_badge(
    velocity_display: str,
    velocity_mph: float,
    velocity_min_mph: Optional[float] = None,
    velocity_max_mph: Optional[float] = None,
) -> Dict[str, str]:
    """Derives the compact side-container badge dynamically from each pitch's velocity range."""
    if velocity_display:
        return {'label': 'VEL', 'value': str(velocity_display)}
    if velocity_min_mph is not None and velocity_max_mph is not None:
        return {
            'label': 'VEL',
            'value': f"{round(float(velocity_min_mph))}–{round(float(velocity_max_mph))} mph",
        }
    return {
        'label': 'VEL',
        'value': f"{round(float(velocity_mph) - 2.0)}–{round(float(velocity_mph) + 2.0)} mph",
    }


for _default_pitch in DEFAULT_ARSENAL_PAYLOAD:
    _default_pitch['menu_badge'] = _build_menu_badge(
        str(_default_pitch.get('velocity_display') or ''),
        float(_default_pitch.get('velocity_mph', 94.0)),
        _default_pitch.get('velocity_min_mph'),
        _default_pitch.get('velocity_max_mph'),
    )
    _default_pitch['animation'] = derive_pitch_animation(_default_pitch)


def arsenal_key(name: str) -> str:
    """Normalizes pitch names for metadata lookup and four-seam alias matching."""
    return str(name or '').strip().lower().replace('four-seam', '4-seam')


ARSENAL_DISPLAY_METADATA = {
    arsenal_key(item['name']): item for item in DEFAULT_ARSENAL_PAYLOAD
}


def build_arsenal_payload(
    pitcher: Any, active_state: Optional[Any] = None
) -> List[Dict[str, Any]]:
    """
    Serializes the pitcher's hydrated arsenal for the client payload.

    The display/Statcast metadata is merged by name so client chips and
    recommendations match the pitch names the engine actually resolves.
    """
    raw = list(getattr(pitcher, 'pitch_arsenal', None) or []) if pitcher else []
    if not raw:
        return [dict(item) for item in DEFAULT_ARSENAL_PAYLOAD]

    metrics_by_name = {}
    if (
        active_state
        and hasattr(active_state, 'baseline_metrics')
        and active_state.baseline_metrics
    ):
        metrics_by_name = active_state.baseline_metrics
    else:
        try:
            from backend.engine.pitching_engine.pitcher_info import evaluate_pitch_arsenal
            metrics_by_name = evaluate_pitch_arsenal(pitcher, raw)
        except Exception:
            metrics_by_name = {}

    payload: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get('name') or item.get('pitch')
        if not name:
            continue
        display = ARSENAL_DISPLAY_METADATA.get(arsenal_key(name), {})
        velocity = float(
            item.get('velocity_mph')
            or item.get('avg_velo_mph')
            or display.get('velocity_mph', 94.0)
        )
        spin = int(
            item.get('spin_rpm')
            or item.get('spin_rate_rpm')
            or item.get('avg_spin_rpm')
            or display.get('spin_rpm', 2400)
        )
        horizontal_break = item.get('horizontal_break_in')
        if horizontal_break is None:
            horizontal_break = item.get('horizontalBreakInches')
        vertical_break = item.get('induced_vertical_break_in')
        if vertical_break is None:
            vertical_break = item.get('inducedVerticalBreakInches')

        m = metrics_by_name.get(name)
        max_radius = round(m.max_radius_inches, 3) if m else 3.0
        effectiveness = round(m.baseline_effectiveness, 1) if m else 80.0
        vel_min = float(
            item.get('velocity_min_mph')
            or display.get('velocity_min_mph', velocity - 2.0)
        )
        vel_max = float(
            item.get('velocity_max_mph')
            or display.get('velocity_max_mph', velocity + 2.0)
        )
        vel_display = str(
            item.get('velocity_display')
            or f"{round(vel_min)}–{round(vel_max)} mph"
        )
        statcast_val = item.get('statcast') or display.get('statcast', {})
        menu_badge = item.get('menu_badge') or _build_menu_badge(
            vel_display, velocity, vel_min, vel_max
        )

        category = str(
            item.get('category')
            or getattr(m, 'category', 'FASTBALL')
            if m
            else item.get('category') or 'FASTBALL'
        )
        animation_source = {
            'animation': item.get('animation'),
            'name': name,
            'category': category,
            'spin_rpm': item.get('spin_rpm')
            if item.get('spin_rpm') is not None
            else item.get('spin_rate_rpm'),
            'spin_rate_rpm': item.get('spin_rate_rpm'),
            'avg_spin_rpm': item.get('avg_spin_rpm'),
            'horizontal_break_in': horizontal_break,
            'induced_vertical_break_in': vertical_break,
        }
        for key in ('spin_axis_deg', 'spinAxisDeg'):
            if item.get(key) is not None:
                animation_source[key] = item.get(key)
        animation = derive_pitch_animation(animation_source)

        payload.append({
            'id': str(item.get('id') or getattr(m, 'pitch_id', '') or arsenal_key(name)),
            'name': name,
            'category': category,
            'velocity_mph': velocity,
            'velocity_min_mph': vel_min,
            'velocity_max_mph': vel_max,
            'velocity_display': vel_display,
            'spin_rpm': spin,
            'spin_rate_rpm': spin,
            'spin_axis_deg': float(animation['spin_axis_deg']),
            'command': float(
                item.get('command')
                or item.get('control_rating')
                or display.get('control_rating', 75.0)
            ),
            'control_rating': float(
                item.get('control_rating')
                or item.get('command')
                or display.get('control_rating', 75.0)
            ),
            'break_rating': float(
                item.get('break_rating') or display.get('break_rating', 80.0)
            ),
            'max_radius_inches': max_radius,
            'sigma': round(m.sigma, 4) if m else round(max_radius / 30.0, 4),
            'effectiveness': effectiveness,
            'horizontal_break_in': float(
                horizontal_break
                if horizontal_break is not None
                else display.get('horizontal_break_in', 0.0)
            ),
            'induced_vertical_break_in': float(
                vertical_break
                if vertical_break is not None
                else display.get('induced_vertical_break_in', 0.0)
            ),
            'tunnel_partners': list(
                item.get('tunnel_partners')
                or (getattr(m, 'tunnel_partners', []) if m else [])
            ),
            'statcast': statcast_val,
            'menu_badge': menu_badge,
            'animation': animation,
        })
    return payload or [dict(item) for item in DEFAULT_ARSENAL_PAYLOAD]

