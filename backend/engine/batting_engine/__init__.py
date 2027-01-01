"""
Batting Engine Package.

Authoritative batting coordination, batter ratings, swing decisions, and
batted-ball contact resolution.
"""

from .batter_info import (
    BatterInstanceManager,
    InGameBatterRatings,
    DEFAULT_BATTER_ZONE_XWOBA,
    DEFAULT_BATTER_RATINGS,
    LEAGUE_AVG_XWOBA,
    normalize_zone_xwoba,
    normalize_traits,
)
from .bat import Bat, BatContactResult, BatSpec, SwingInput, sanitize_delivery_for_bat
from .engine import BattingEngine, BatterActivity

__all__ = [
    'Bat',
    'BatContactResult',
    'BatSpec',
    'BattingEngine',
    'BatterActivity',
    'SwingInput',
    'sanitize_delivery_for_bat',
    'BatterInstanceManager',
    'InGameBatterRatings',
    'DEFAULT_BATTER_ZONE_XWOBA',
    'DEFAULT_BATTER_RATINGS',
    'LEAGUE_AVG_XWOBA',
    'normalize_zone_xwoba',
    'normalize_traits',
]
