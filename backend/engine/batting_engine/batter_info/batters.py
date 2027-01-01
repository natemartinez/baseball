"""
In-Game Batter State & Rating Normalization.

Hydrates batter ratings, handedness, per-batter strike zone bounds, and
13-zone xwOBA from the authoritative Player model without mutating persistent
records. All missing values fall back to neutral league defaults rather than
a specific player's profile.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from backend.engine.models.player import (
    DEFAULT_SZ_BOT,
    DEFAULT_SZ_TOP,
    Player,
    _resolve_zone_key,
    _to_finite_float,
)

LEAGUE_AVG_XWOBA = 0.315

# Neutral 13-zone xwOBA profile centered at league average (0.315).
# A batter's stored zone_xwoba overrides these when present.
DEFAULT_BATTER_ZONE_XWOBA: Dict[str, float] = {
    'upper-in': LEAGUE_AVG_XWOBA,
    'upper-middle': LEAGUE_AVG_XWOBA,
    'upper-away': LEAGUE_AVG_XWOBA,
    'middle-in': LEAGUE_AVG_XWOBA,
    'heart': LEAGUE_AVG_XWOBA,
    'middle-away': LEAGUE_AVG_XWOBA,
    'lower-in': LEAGUE_AVG_XWOBA,
    'lower-middle': LEAGUE_AVG_XWOBA,
    'lower-away': LEAGUE_AVG_XWOBA,
    'chase-high': LEAGUE_AVG_XWOBA,
    'chase-low': LEAGUE_AVG_XWOBA,
    'chase-in': LEAGUE_AVG_XWOBA,
    'chase-away': LEAGUE_AVG_XWOBA,
}

DEFAULT_BATTER_RATINGS: Dict[str, float] = {
    'power': 60.0,
    'contact': 60.0,
    'vision': 60.0,
    'speed': 50.0,
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _raw_batter_value(batter: Any, key: str, default: float) -> float:
    """Reads a value from a Player, a dict payload, or a ratings map."""
    if batter is None:
        return default

    if isinstance(batter, dict):
        direct = batter.get(key)
        if direct is not None:
            return float(direct)
        ratings = batter.get('ratings') or {}
        if isinstance(ratings, dict):
            for rating_key, value in ratings.items():
                if str(rating_key).lower() == key.lower():
                    return float(value)
        return default

    getter = getattr(batter, 'get_rating', None)
    if callable(getter):
        return float(getter(key, default))

    ratings = getattr(batter, 'ratings', None)
    if isinstance(ratings, dict):
        for rating_key, value in ratings.items():
            if str(rating_key).lower() == key.lower():
                return float(value)

    value = getattr(batter, key, None)
    return float(value) if value is not None else default


def get_batter_hand(batter: Any) -> str:
    """Returns the batter's side ('L' or 'R'), defaulting to right-handed."""
    if batter is None:
        return 'R'

    if isinstance(batter, dict):
        raw = (
            batter.get('handedness')
            or batter.get('bats')
            or (batter.get('vitals') or {}).get('bats')
        )
    else:
        raw = getattr(batter, 'handedness', None)
        vitals = getattr(batter, 'vitals', None)
        if not raw and isinstance(vitals, dict):
            raw = vitals.get('bats') or vitals.get('handedness')

    text = str(raw or 'R').upper()
    if text.startswith('L'):
        return 'L'
    return 'R'


def get_effective_batter_side(batter: Any, pitcher_hand: str = 'R') -> str:
    """Resolves switch-hitters to the side opposite the pitcher."""
    if batter is None:
        return 'R'

    raw = None
    if isinstance(batter, dict):
        raw = (
            batter.get('handedness')
            or batter.get('bats')
            or (batter.get('vitals') or {}).get('bats')
        )
    else:
        raw = getattr(batter, 'handedness', None)
        vitals = getattr(batter, 'vitals', None)
        if not raw and isinstance(vitals, dict):
            raw = vitals.get('bats') or vitals.get('handedness')

    text = str(raw or 'R').upper()
    if text.startswith('S'):
        return 'L' if str(pitcher_hand).upper().startswith('R') else 'R'
    if text.startswith('L'):
        return 'L'
    return 'R'


def normalize_zone_xwoba(raw_zones: Any) -> Dict[str, float]:
    """
    Normalizes a batter's zone xwOBA data into a complete 13-zone map.

    Accepts:
      - a {canonical_zone_name: xwoba} dict
      - a list of {zone|name, xwoba} dicts (legacy SLG-only entries ignored)
    """
    zones = dict(DEFAULT_BATTER_ZONE_XWOBA)
    if raw_zones is None:
        return zones

    if isinstance(raw_zones, dict):
        for zone_name, raw_value in raw_zones.items():
            if not isinstance(zone_name, str):
                continue
            name = zone_name.lower().strip()
            if name not in DEFAULT_BATTER_ZONE_XWOBA:
                continue
            value = _to_finite_float(raw_value)
            if value is None:
                continue
            zones[name] = round(_clamp(value, 0.000, 1.000), 3)
        return zones

    if isinstance(raw_zones, list):
        for item in raw_zones:
            if not isinstance(item, dict) or 'xwoba' not in item:
                continue
            value = _to_finite_float(item.get('xwoba'))
            if value is None:
                continue
            raw_name = item.get('name')
            if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
                raw_name = item.get('zone')
            resolved = _resolve_zone_key(raw_name)
            if resolved is None:
                continue
            name = resolved.lower().strip()
            if name not in DEFAULT_BATTER_ZONE_XWOBA:
                continue
            zones[name] = round(_clamp(value, 0.000, 1.000), 3)

    return zones


def _resolve_strike_zone_bounds(batter: Any) -> Tuple[float, float]:
    """Resolves per-batter (sz_bot, sz_top) in feet via Player or 4-tier fallback."""
    if batter is None:
        return (DEFAULT_SZ_BOT, DEFAULT_SZ_TOP)

    bounds_fn = getattr(batter, 'get_strike_zone_bounds', None)
    if callable(bounds_fn):
        sz_bot, sz_top = bounds_fn()
        return (float(sz_bot), float(sz_top))

    if isinstance(batter, dict):
        sz_bot = batter.get('sz_bot')
        sz_top = batter.get('sz_top')
        vitals = batter.get('vitals')
    else:
        sz_bot = getattr(batter, 'sz_bot', None)
        sz_top = getattr(batter, 'sz_top', None)
        vitals = getattr(batter, 'vitals', None)

    return Player(
        name='Batter',
        sz_bot=sz_bot,
        sz_top=sz_top,
        vitals=vitals if isinstance(vitals, dict) else None,
    ).get_strike_zone_bounds()


def _extract_raw_zone_xwoba(batter: Any) -> Any:
    """Extracts explicit zone_xwoba or xwOBA-bearing lists without reading SLG dicts."""
    if batter is None:
        return None

    raw_xwoba = (
        batter.get('zone_xwoba')
        if isinstance(batter, dict)
        else getattr(batter, 'zone_xwoba', None)
    )
    if raw_xwoba is not None:
        return raw_xwoba

    for key in ('hot_zones', 'zones'):
        candidate = (
            batter.get(key)
            if isinstance(batter, dict)
            else getattr(batter, key, None)
        )
        if isinstance(candidate, list) and any(
            isinstance(item, dict) and 'xwoba' in item for item in candidate
        ):
            return candidate

    return None


def normalize_traits(batter: Any) -> List[str]:
    """Converts trait records/strings into a stable list of display names."""
    if batter is None:
        return []

    raw_traits = getattr(batter, 'traits', None)
    if raw_traits is None and isinstance(batter, dict):
        raw_traits = batter.get('traits')
    if not isinstance(raw_traits, list):
        return []

    names: List[str] = []
    for trait in raw_traits:
        if isinstance(trait, str):
            names.append(trait)
        elif isinstance(trait, dict):
            name = trait.get('name') or trait.get('trait') or trait.get('id')
            if name:
                names.append(str(name))
    return names


@dataclass
class InGameBatterRatings:
    """Encapsulates in-game adjusted ratings for a batter in an active game."""
    batter_id: Any
    batter_name: str
    handedness: str
    batter_side: str
    power: float
    contact: float
    vision: float
    speed: float
    effective_contact: float
    effective_discipline: float
    zone_xwoba: Dict[str, float]
    sz_bot: float = DEFAULT_SZ_BOT
    sz_top: float = DEFAULT_SZ_TOP

    def to_dict(self) -> Dict[str, Any]:
        return {
            'batter_id': self.batter_id,
            'batter_name': self.batter_name,
            'handedness': self.handedness,
            'batter_side': self.batter_side,
            'power': round(self.power, 1),
            'contact': round(self.contact, 1),
            'vision': round(self.vision, 1),
            'speed': round(self.speed, 1),
            'effective_contact': round(self.effective_contact, 1),
            'effective_discipline': round(self.effective_discipline, 1),
            'sz_bot': round(float(self.sz_bot), 3),
            'sz_top': round(float(self.sz_top), 3),
            'zone_xwoba': dict(self.zone_xwoba),
        }


class BatterInstanceManager:
    """Calculates in-game situational ratings without mutating player records."""

    @classmethod
    def get_adjusted_ratings(
        cls,
        batter: Any,
        balls: int = 0,
        strikes: int = 0,
        pitcher_hand: str = 'R',
    ) -> InGameBatterRatings:
        if batter is None:
            batter_id, batter_name = None, 'Batter'
        elif isinstance(batter, dict):
            batter_id = batter.get('id')
            batter_name = str(batter.get('name') or 'Batter')
        else:
            batter_id = getattr(batter, 'id', None)
            batter_name = str(getattr(batter, 'name', None) or 'Batter')

        power = _raw_batter_value(batter, 'power', DEFAULT_BATTER_RATINGS['power'])
        contact = _raw_batter_value(batter, 'contact', DEFAULT_BATTER_RATINGS['contact'])
        vision = _raw_batter_value(batter, 'vision', DEFAULT_BATTER_RATINGS['vision'])
        speed = _raw_batter_value(batter, 'speed', DEFAULT_BATTER_RATINGS['speed'])

        handedness = get_batter_hand(batter)
        batter_side = get_effective_batter_side(batter, pitcher_hand)
        pitcher_side = 'L' if str(pitcher_hand).upper().startswith('L') else 'R'

        # Small platoon adjustment when the batter has the opposite hand.
        platoon = 2.0 if batter_side != pitcher_side else 0.0
        effective_contact = contact + platoon
        # Count leverage (including two-strike protection) lives in the swing
        # model, so discipline is the batter's raw vision here.
        effective_discipline = vision

        sz_bot, sz_top = _resolve_strike_zone_bounds(batter)
        raw_zone_xwoba = _extract_raw_zone_xwoba(batter)

        return InGameBatterRatings(
            batter_id=batter_id,
            batter_name=batter_name,
            handedness=handedness,
            batter_side=batter_side,
            power=max(20.0, min(105.0, power)),
            contact=max(20.0, min(105.0, contact)),
            vision=max(20.0, min(105.0, vision)),
            speed=max(20.0, min(105.0, speed)),
            effective_contact=effective_contact,
            effective_discipline=effective_discipline,
            zone_xwoba=normalize_zone_xwoba(raw_zone_xwoba),
            sz_bot=sz_bot,
            sz_top=sz_top,
        )

