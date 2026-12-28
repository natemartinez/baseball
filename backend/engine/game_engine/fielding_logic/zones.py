"""
Authoritative Fielding Responsibility Zones.

Defines lateral (x), depth (y), and Statcast spray-angle (deg) responsibility
boundaries (1 unit = 1 ft, mapped to Three.js [x, 0, -y]). Zone designation
governs ONLY fielder eligibility and assignment—it never alters catch
probability or physical reach.
"""

from dataclasses import dataclass
import math
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class FieldingZone:
    """Statcast responsibility box/wedge (None = unbounded side)."""

    position_id: str
    x_min: Optional[float]
    x_max: Optional[float]
    y_min: Optional[float]
    y_max: Optional[float]
    angle_min_deg: Optional[float] = None
    angle_max_deg: Optional[float] = None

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

        if self.angle_min_deg is not None or self.angle_max_deg is not None:
            if y <= 0.0:
                return False
            r = math.hypot(x, y)
            phi_deg = math.degrees(math.atan2(x, y)) if r > 1e-6 else 0.0
            angle_slack_deg = (
                math.degrees(math.atan2(m, max(1.0, r))) if m > 0.0 else 0.0
            )
            if (
                self.angle_min_deg is not None
                and phi_deg < self.angle_min_deg - angle_slack_deg
            ):
                return False
            if (
                self.angle_max_deg is not None
                and phi_deg > self.angle_max_deg + angle_slack_deg
            ):
                return False

        return True


FIELDING_ZONES: Dict[str, FieldingZone] = {
    'C': FieldingZone('C', -40.0, 40.0, -30.0, 50.0),
    'P': FieldingZone('P', -15.0, 15.0, 25.0, 80.0),
    '1B': FieldingZone('1B', 15.0, 90.0, 35.0, 120.0),
    '2B': FieldingZone('2B', 0.0, 65.0, 65.0, 155.0),
    'SS': FieldingZone('SS', -65.0, 0.0, 65.0, 155.0),
    '3B': FieldingZone('3B', -90.0, -15.0, 35.0, 120.0),
    'LF': FieldingZone('LF', None, -40.0, 115.0, None, None, -15.0),
    'CF': FieldingZone('CF', None, None, 145.0, None, -22.5, 22.5),
    'RF': FieldingZone('RF', 40.0, None, 115.0, None, 15.0, None),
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
