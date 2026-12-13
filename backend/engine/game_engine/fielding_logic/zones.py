"""
Authoritative Fielding Responsibility Zones.

Defines lateral (x) and depth (y) Statcast responsibility boundaries (1 unit = 1 ft,
mapped to Three.js [x, 0, -y]). Zone designation governs ONLY fielder eligibility
and assignment—it never alters catch probability or physical reach.
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class FieldingZone:
    """Axis-aligned Statcast responsibility box (None = unbounded side)."""

    position_id: str
    x_min: Optional[float]
    x_max: Optional[float]
    y_min: Optional[float]
    y_max: Optional[float]

    def contains(self, x: float, y: float, margin_ft: float = 0.0) -> bool:
        m = max(0.0, float(margin_ft))
        if self.x_min is not None and x < self.x_min - m:
            return False
        if self.x_max is not None and x > self.x_max + m:
            return False
        if self.y_min is not None and y < self.y_min - m:
            return False
        if self.y_max is not None and y > self.y_max + m:
            return False
        return True


FIELDING_ZONES: Dict[str, FieldingZone] = {
    'C': FieldingZone('C', -40.0, 40.0, -30.0, 50.0),
    'P': FieldingZone('P', -45.0, 45.0, 25.0, 110.0),
    '1B': FieldingZone('1B', 30.0, 90.0, 35.0, 120.0),
    '2B': FieldingZone('2B', 0.0, 65.0, 65.0, 155.5),
    'SS': FieldingZone('SS', -65.0, 0.0, 65.0, 155.5),
    '3B': FieldingZone('3B', -90.0, -30.0, 35.0, 120.0),
    'LF': FieldingZone('LF', None, -40.0, 115.0, None),
    'CF': FieldingZone('CF', -55.0, 55.0, 145.0, None),
    'RF': FieldingZone('RF', 40.0, None, 115.0, None),
}


def is_in_responsibility_zone(
    position_id: str,
    x: float,
    y: float,
    margin_ft: float = 0.0,
) -> bool:
    """Returns True when (x, y) falls within `position_id`'s responsibility zone."""
    zone = FIELDING_ZONES.get(str(position_id or '').upper().strip())
    if zone is None:
        return True
    return zone.contains(float(x), float(y), margin_ft=margin_ft)


def eligible_positions_for_point(
    x: float,
    y: float,
    *,
    margin_ft: float = 0.0,
    include_catcher: bool = False,
) -> Tuple[str, ...]:
    """Returns all position IDs whose responsibility zone covers `(x, y)`."""
    matches = []
    for pos_id, zone in FIELDING_ZONES.items():
        if not include_catcher and pos_id == 'C':
            continue
        if zone.contains(float(x), float(y), margin_ft=margin_ft):
            matches.append(pos_id)
    return tuple(matches)
