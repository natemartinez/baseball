"""
Active Defense Spatial Resolver.

Maintains 3D field coordinates, starting depths, and positioning adjustments
for the 8 active defensive fielders (P, 1B, 2B, 3B, SS, LF, CF, RF).
"""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple

from backend.engine.models.player import (
    DEFAULT_DEFENSIVE_RATINGS,
    Player,
    hydrate_fielder_ratings,
)

STANDARD_FIELDER_COORDINATES: Dict[str, Tuple[float, float]] = {
    "P": (0.0, 60.5),
    "1B": (63.3, 81.0),
    "2B": (45.0, 115.0),
    "3B": (-60.5, 78.1),
    "SS": (-45.0, 115.0),
    "LF": (-122.0, 268.0),
    "CF": (0.0, 335.0),
    "RF": (122.0, 268.0),
}

ALIGNMENT_OFFSETS: Dict[str, Dict[str, Tuple[float, float]]] = {
    "STANDARD": {},
    "INFIELD_IN": {
        "1B": (-3.0, -14.0),
        "2B": (-3.0, -22.0),
        "3B": (3.0, -14.0),
        "SS": (3.0, -22.0),
    },
    "NO_DOUBLES": {
        "1B": (5.0, 4.0),
        "2B": (2.0, 5.0),
        "3B": (-5.0, 4.0),
        "SS": (-2.0, 5.0),
        "LF": (-6.0, 20.0),
        "CF": (0.0, 22.0),
        "RF": (6.0, 20.0),
    },
    "PULL_SHADE_L": {
        "1B": (-12.0, 2.0),
        "2B": (-18.0, 0.0),
        "3B": (-5.0, 4.0),
        "SS": (-12.0, 4.0),
        "LF": (-8.0, 4.0),
        "CF": (-14.0, 2.0),
        "RF": (-14.0, -4.0),
    },
    "PULL_SHADE_R": {
        "1B": (5.0, 4.0),
        "2B": (12.0, 4.0),
        "3B": (12.0, 2.0),
        "SS": (18.0, 0.0),
        "LF": (14.0, -4.0),
        "CF": (14.0, 2.0),
        "RF": (8.0, 4.0),
    },
}

_LATE_INNING_THRESHOLD = 7
_CLOSE_GAME_RUN_DIFF = 2
_NO_DOUBLES_MAX_LEAD = 3


def _read_hand_attr(player: Any, *keys: str) -> Optional[str]:
    """Reads handedness/bats/throws from a Player, dict, or vitals mapping."""
    if player is None:
        return None
    if isinstance(player, dict):
        for key in keys:
            val = player.get(key)
            if val is not None:
                return str(val)
        vitals = player.get("vitals")
        if isinstance(vitals, dict):
            for key in keys:
                val = vitals.get(key)
                if val is not None:
                    return str(val)
        return None

    for key in keys:
        val = getattr(player, key, None)
        if val is not None:
            return str(val)
    vitals = getattr(player, "vitals", None)
    if isinstance(vitals, dict):
        for key in keys:
            val = vitals.get(key)
            if val is not None:
                return str(val)
    return None


def _resolve_effective_batter_hand(batter: Any, pitcher: Optional[Any]) -> str:
    """Resolves effective batter side ('L' or 'R'), handling switch hitters ('S')."""
    raw_pitcher_throws = _read_hand_attr(pitcher, "throws", "handedness") or "R"
    pitcher_throws = "L" if raw_pitcher_throws.strip().upper().startswith("L") else "R"

    raw_batter_bats = _read_hand_attr(batter, "bats", "handedness") or "R"
    bats_code = raw_batter_bats.strip().upper()
    if bats_code.startswith("S"):
        return "L" if pitcher_throws == "R" else "R"
    if bats_code.startswith("L"):
        return "L"
    return "R"


def _resolve_alignment(
    *,
    batter: Optional[Any] = None,
    pitcher: Optional[Any] = None,
    outs: int = 0,
    bases: Optional[Dict[str, Any]] = None,
    inning: int = 1,
    score_diff: int = 0,
    team_strategy: Optional[Any] = None,
    flow_state: Optional[Any] = None,
    defense_override: Optional[Any] = None,
) -> Tuple[str, str]:
    """Resolves defensive alignment key and human-readable reason in O(1)."""
    raw_override = defense_override
    if raw_override is not None and not isinstance(raw_override, str):
        if hasattr(raw_override, "defense_alignment"):
            raw_override = getattr(raw_override, "defense_alignment", None)
        elif isinstance(raw_override, dict):
            raw_override = raw_override.get("defense_alignment")

    if raw_override is not None:
        cleaned = str(raw_override).strip().upper()
        if cleaned:
            if cleaned in ALIGNMENT_OFFSETS:
                return cleaned, f"Manager override: {cleaned}"
            return (
                "STANDARD",
                f"Unknown defense override '{raw_override}'; defaulting to STANDARD",
            )

    if team_strategy is None:
        return "STANDARD", "Standard defensive alignment"

    eff_inning = int(inning)
    eff_outs = int(outs)
    eff_score_diff = int(score_diff)
    if flow_state is not None:
        if inning == 1:
            eff_inning = int(getattr(flow_state, "inning", inning))
        if outs == 0:
            eff_outs = int(getattr(flow_state, "outs", outs))
        if score_diff == 0:
            eff_score_diff = int(getattr(flow_state, "score_diff", score_diff))

    manager = getattr(team_strategy, "manager", None)
    analytics = getattr(team_strategy, "analytics", None)
    infield_in_bias = float(getattr(manager, "infield_in_bias", 0.0) or 0.0)
    no_doubles_bias = float(getattr(manager, "no_doubles_bias", 0.0) or 0.0)
    shift_aggressiveness = float(getattr(analytics, "shift_aggressiveness", 0.0) or 0.0)

    runner_on_third = bool(isinstance(bases, dict) and bases.get("third") is not None)
    if (
        runner_on_third
        and eff_outs < 2
        and abs(eff_score_diff) <= _CLOSE_GAME_RUN_DIFF
        and infield_in_bias >= 0.5
    ):
        return "INFIELD_IN", "Infield in: runner on 3rd, <2 outs in close game"

    if (
        eff_inning >= _LATE_INNING_THRESHOLD
        and 0 < eff_score_diff <= _NO_DOUBLES_MAX_LEAD
        and no_doubles_bias >= 0.5
    ):
        return "NO_DOUBLES", "No-doubles alignment: protecting late-inning lead"

    if shift_aggressiveness >= 0.6 and batter is not None:
        batter_hand = _resolve_effective_batter_hand(batter, pitcher)
        if batter_hand == "L":
            return "PULL_SHADE_R", "Pull shade vs LHB"
        return "PULL_SHADE_L", "Pull shade vs RHB"

    return "STANDARD", "Standard defensive alignment"


_INFIELD_POSITIONS = frozenset({"P", "C", "1B", "2B", "3B", "SS"})


def _make_default_fielder(pos: str) -> Player:
    """Creates an MLB-average (65.0) fallback Player for an unpopulated position."""
    return Player(
        name=f"Default {pos}",
        position=pos,
        ratings={"speed": 65.0, "fielding": 65.0, **DEFAULT_DEFENSIVE_RATINGS},
    )


@dataclass
class FielderState:
    player: Player
    position_id: str
    x: float
    y: float
    depth_ft: float
    is_infield: bool = field(init=False)
    sprint_speed_fps: float = field(init=False)
    reaction_delay_s: float = field(init=False)
    route_efficiency: float = field(init=False)
    reach_radius_ft: float = field(init=False)
    glove_radius_ft: float = field(init=False)
    max_vertical_reach_ft: float = field(init=False)
    effective_speed: float = field(init=False)
    fielding_rating: float = field(init=False)
    range_rating: float = field(init=False)
    reaction_rating: float = field(init=False)
    route_rating: float = field(init=False)
    baseball_iq: float = field(init=False)
    arm_strength_rating: float = field(init=False)
    transfer_speed_rating: float = field(init=False)

    def __post_init__(self) -> None:
        self.is_infield = (self.position_id or "").upper().strip() in _INFIELD_POSITIONS
        self.sprint_speed_fps = float(self.player.get_sprint_speed_fps())
        self.reaction_delay_s = float(self.player.get_reaction_time_s())
        self.route_efficiency = float(self.player.get_route_efficiency())
        self.reach_radius_ft = float(self.player.get_reach_radius_ft())
        self.glove_radius_ft = float(self.player.get_glove_radius_ft())
        self.max_vertical_reach_ft = float(self.player.get_max_vertical_reach_ft())

        hydrated = hydrate_fielder_ratings(self.player.ratings or {}, self.player.position)
        self.effective_speed = float(hydrated["effective_speed"])
        self.fielding_rating = float(self.player.get_defensive_rating("fielding"))
        self.range_rating = float(self.player.get_defensive_rating("range"))
        self.reaction_rating = float(self.player.get_defensive_rating("reaction"))
        self.route_rating = float(self.player.get_defensive_rating("route_efficiency"))
        self.baseball_iq = float(self.player.get_defensive_rating("baseball_iq"))
        self.arm_strength_rating = float(self.player.get_defensive_rating("arm_strength"))
        self.transfer_speed_rating = float(self.player.get_defensive_rating("transfer_speed"))

    def distance_to(self, x: float, y: float) -> float:
        """Returns 2D Euclidean distance (ft) from this fielder's start position to (x, y)."""
        return math.hypot(x - self.x, y - self.y)

    def estimated_arrival_time(self, x: float, y: float) -> float:
        """Estimates arrival time (s) from reaction delay and effective sprint speed."""
        eff_speed = max(1e-6, self.sprint_speed_fps * self.route_efficiency)
        return self.reaction_delay_s + self.distance_to(x, y) / eff_speed

    def can_slide(self) -> bool:
        """Returns True if speed (>= 45) or range (>= 55) meets the sliding catch threshold."""
        return self.effective_speed >= 45.0 or self.range_rating >= 55.0


def _make_catcher_state(player: Optional[Player] = None) -> FielderState:
    """Builds the catcher FielderState at home plate from a Player or default 'C'."""
    c_player = player if player is not None else _make_default_fielder("C")
    return FielderState(
        player=c_player,
        position_id="C",
        x=0.0,
        y=-2.5,
        depth_ft=2.5,
    )


def _serialize_fielder_state(state: FielderState) -> Dict[str, Any]:
    """Serializes a FielderState including full hydrated kinematics and defensive ratings."""
    return {
        "position_id": state.position_id,
        "player_id": getattr(state.player, "id", None),
        "player_name": getattr(state.player, "name", f"Default {state.position_id}"),
        "x": state.x,
        "y": state.y,
        "depth_ft": state.depth_ft,
        "speed": round(
            float(
                state.player.get_rating("speed", state.effective_speed)
                if hasattr(state.player, "get_rating")
                else getattr(state.player, "speed", state.effective_speed)
            ),
            1,
        ),
        "sprint_speed_fps": round(float(state.sprint_speed_fps), 2),
        "reaction_delay_s": round(float(state.reaction_delay_s), 4),
        "route_efficiency": round(float(state.route_efficiency), 4),
        "fielding": round(float(state.fielding_rating), 1),
        "range": round(float(state.range_rating), 1),
        "reaction": round(float(state.reaction_rating), 1),
        "baseball_iq": round(float(state.baseball_iq), 1),
        "arm_strength": round(float(state.arm_strength_rating), 1),
        "transfer_speed": round(float(state.transfer_speed_rating), 1),
    }


@dataclass
class ActiveDefense:
    fielders: Dict[str, FielderState]
    alignment: str = "STANDARD"
    alignment_reason: str = "Standard defensive alignment"
    catcher: Optional[FielderState] = None

    def get_fielder(self, position_id: str) -> Optional[FielderState]:
        """Safely fetch a fielder state by standard position code."""
        pos = position_id.upper().strip() if position_id else ""
        if pos == "C":
            return self.catcher
        return self.fielders.get(pos)

    def infielders(self) -> List[FielderState]:
        """Returns all active infielders (P, C, 1B, 2B, 3B, SS)."""
        return [f for f in self.fielders.values() if f.is_infield]

    def outfielders(self) -> List[FielderState]:
        """Returns all active outfielders (LF, CF, RF)."""
        return [f for f in self.fielders.values() if not f.is_infield]

    def nearest_fielder_to(
        self,
        x: float,
        y: float,
        *,
        outfield_only: bool = False,
        by_eta: bool = False,
    ) -> FielderState:
        """
        Finds the closest fielder to (x, y) by Euclidean distance, or by
        estimated arrival time (reaction delay + effective sprint ETA) when by_eta=True.
        """
        pool = self.outfielders() if outfield_only else list(self.fielders.values())
        if not pool:
            raise ValueError("No fielders available in ActiveDefense pool")
        if by_eta:
            return min(pool, key=lambda f: (f.estimated_arrival_time(x, y), f.distance_to(x, y)))
        return min(pool, key=lambda f: f.distance_to(x, y))

    def to_dict(self) -> Dict[str, Any]:
        """Serializes alignment metadata, 8-position fielder states, and catcher state."""
        catcher_state = self.catcher if self.catcher is not None else _make_catcher_state()
        return {
            "alignment": self.alignment,
            "alignment_reason": self.alignment_reason,
            "fielders": {
                pos: _serialize_fielder_state(state)
                for pos, state in self.fielders.items()
            },
            "catcher": _serialize_fielder_state(catcher_state),
        }

    @classmethod
    def default(cls) -> "ActiveDefense":
        """Instantiates default 8-man defense plus catcher at standard coordinates."""
        fielders: Dict[str, FielderState] = {}
        for pos, (std_x, std_y) in STANDARD_FIELDER_COORDINATES.items():
            p = _make_default_fielder(pos)
            fielders[pos] = FielderState(
                player=p,
                position_id=pos,
                x=std_x,
                y=std_y,
                depth_ft=round(math.hypot(std_x, std_y), 1),
            )
        return cls(fielders=fielders, catcher=_make_catcher_state())

    @classmethod
    def from_lineup(
        cls,
        defending_lineup: List[Player],
        pitcher: Optional[Player] = None,
        *,
        batter: Optional[Any] = None,
        outs: int = 0,
        bases: Optional[Dict[str, Any]] = None,
        inning: int = 1,
        score_diff: int = 0,
        team_strategy: Optional[Any] = None,
        flow_state: Optional[Any] = None,
        defense_override: Optional[str] = None,
    ) -> "ActiveDefense":
        """
        Builds ActiveDefense from the defending lineup and active pitcher,
        applying O(1) alignment offsets and spatial depth offsets from positioning rating.
        """
        alignment, alignment_reason = _resolve_alignment(
            batter=batter,
            pitcher=pitcher,
            outs=outs,
            bases=bases,
            inning=inning,
            score_diff=score_diff,
            team_strategy=team_strategy,
            flow_state=flow_state,
            defense_override=defense_override,
        )
        alignment_offsets = ALIGNMENT_OFFSETS.get(alignment, {})

        lineup_by_pos: Dict[str, Player] = {}
        catcher_player: Optional[Player] = None
        if defending_lineup:
            for p in defending_lineup:
                pos = str(getattr(p, "position", "") or "").upper().strip()
                if pos == "C" and catcher_player is None:
                    catcher_player = p
                elif pos in STANDARD_FIELDER_COORDINATES and pos not in lineup_by_pos:
                    lineup_by_pos[pos] = p

        fielders: Dict[str, FielderState] = {}
        for pos, (std_x, std_y) in STANDARD_FIELDER_COORDINATES.items():
            if pos == "P":
                player = pitcher or lineup_by_pos.get("P")
                if player is None:
                    player = _make_default_fielder("P")
            else:
                player = lineup_by_pos.get(pos)
                if player is None:
                    player = _make_default_fielder(pos)

            pos_rating = player.get_defensive_rating("positioning")

            # Positioning depth shading
            if pos in ("LF", "CF", "RF"):
                # Outfielders shade deeper/shallower: +10 rating ~ +3.5 ft depth
                offset_y = (pos_rating - 65.0) * 0.35
                curr_x = std_x
                curr_y = std_y + offset_y
            elif pos in ("1B", "2B", "3B", "SS"):
                # Infielders adjust depth: +10 rating ~ +1.5 ft depth
                offset_y = (pos_rating - 65.0) * 0.15
                curr_x = std_x
                curr_y = std_y + offset_y
            else:
                curr_x = std_x
                curr_y = std_y

            dx, dy = alignment_offsets.get(pos, (0.0, 0.0))
            curr_x += dx
            curr_y += dy

            depth = math.hypot(curr_x, curr_y)
            fielders[pos] = FielderState(
                player=player,
                position_id=pos,
                x=round(curr_x, 1),
                y=round(curr_y, 1),
                depth_ft=round(depth, 1),
            )

        return cls(
            fielders=fielders,
            alignment=alignment,
            alignment_reason=alignment_reason,
            catcher=_make_catcher_state(catcher_player),
        )

