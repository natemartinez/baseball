"""
Batting Engine Package.

Authoritative batting coordination, batter ratings, swing decisions, and
batted-ball contact resolution.
"""

from .batter_info import (
    BatterInstanceManager,
    InGameBatterRatings,
    DEFAULT_BATTER_ZONES,
    DEFAULT_BATTER_RATINGS,
    LEAGUE_AVG_SLG,
    normalize_hot_zones,
    normalize_traits,
)
from .swing_decision import BatterStrategy, SwingEvaluation
from .bat import Bat, BatContactResult, BatSpec, SwingInput, sanitize_delivery_for_bat
from .ai_swing import CpuSwingPlanner
from .engine import BattingEngine, BatterActivity

__all__ = [
    'Bat',
    'BatContactResult',
    'BatSpec',
    'BattingEngine',
    'BatterActivity',
    'BatterStrategy',
    'CpuSwingPlanner',
    'SwingEvaluation',
    'SwingInput',
    'sanitize_delivery_for_bat',
    'BatterInstanceManager',
    'InGameBatterRatings',
    'DEFAULT_BATTER_ZONES',
    'DEFAULT_BATTER_RATINGS',
    'LEAGUE_AVG_SLG',
    'normalize_hot_zones',
    'normalize_traits',
]
