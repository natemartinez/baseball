import math
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_SZ_BOT = 1.50
DEFAULT_SZ_TOP = 3.50
SZ_MIN_FT = 0.5
SZ_MAX_FT = 5.5
SZ_BOT_HEIGHT_RATIO = 0.270
SZ_TOP_HEIGHT_RATIO = 0.535

_NUMERIC_ZONE_MAP: Dict[int, str] = {
    1: "upper-in",
    2: "upper-middle",
    3: "upper-away",
    4: "middle-in",
    5: "heart",
    6: "middle-away",
    7: "lower-in",
    8: "lower-middle",
    9: "lower-away",
}

DEFENSIVE_RATING_KEYS: Tuple[str, ...] = (
    "reaction",
    "route_efficiency",
    "range",
    "fielding",
    "transfer_speed",
    "arm_strength",
    "arm_accuracy",
    "body_control",
    "positioning",
    "baseball_iq",
)

DEFAULT_DEFENSIVE_RATINGS: Dict[str, float] = {
    "reaction": 65.0,
    "route_efficiency": 65.0,
    "range": 65.0,
    "fielding": 65.0,
    "transfer_speed": 65.0,
    "arm_strength": 65.0,
    "arm_accuracy": 65.0,
    "body_control": 65.0,
    "positioning": 65.0,
    "baseball_iq": 65.0,
}

POSITION_WEIGHTS: Dict[str, Dict[str, float]] = {
    "SS": {
        "range": 0.35,
        "reaction": 0.20,
        "arm_strength": 0.20,
        "transfer_speed": 0.10,
        "fielding": 0.10,
        "arm_accuracy": 0.05,
    },
    "2B": {
        "range": 0.35,
        "reaction": 0.20,
        "transfer_speed": 0.25,
        "fielding": 0.10,
        "arm_strength": 0.05,
        "arm_accuracy": 0.05,
    },
    "3B": {
        "arm_strength": 0.30,
        "reaction": 0.25,
        "fielding": 0.20,
        "range": 0.15,
        "transfer_speed": 0.05,
        "arm_accuracy": 0.05,
    },
    "1B": {
        "fielding": 0.50,
        "reaction": 0.20,
        "range": 0.10,
        "arm_accuracy": 0.10,
        "arm_strength": 0.05,
        "transfer_speed": 0.05,
    },
    "CF": {
        "range": 0.40,
        "reaction": 0.25,
        "route_efficiency": 0.20,
        "arm_strength": 0.10,
        "arm_accuracy": 0.03,
        "fielding": 0.02,
    },
    "RF": {
        "arm_strength": 0.30,
        "range": 0.25,
        "reaction": 0.20,
        "route_efficiency": 0.15,
        "arm_accuracy": 0.07,
        "fielding": 0.03,
    },
    "LF": {
        "range": 0.30,
        "reaction": 0.25,
        "route_efficiency": 0.20,
        "arm_strength": 0.10,
        "fielding": 0.10,
        "arm_accuracy": 0.05,
    },
}

POSITION_GATES: Dict[str, List[Tuple[str, float, float]]] = {
    "SS": [("range", 60.0, 15.0), ("arm_strength", 55.0, 15.0)],
    "2B": [("range", 50.0, 10.0)],
    "3B": [("arm_strength", 60.0, 15.0)],
    "1B": [],  # Handled via custom height/fielding check
    "CF": [("range", 65.0, 20.0)],
    "RF": [("arm_strength", 55.0, 10.0)],
    "LF": [],
}

_INFIELD_POSITIONS = frozenset({"P", "C", "1B", "2B", "3B", "SS"})


def _extract_raw_rating(raw: Dict[str, Any], key: str) -> Optional[float]:
    """Case- and space/underscore-insensitive lookup for a numeric rating."""
    if not raw:
        return None
    if key in raw and raw[key] is not None:
        return float(raw[key])
    target = key.lower().strip().replace(" ", "_")
    for k, v in raw.items():
        if v is not None and str(k).lower().strip().replace(" ", "_") == target:
            return float(v)
    return None


def _clamp_unit(rating: float) -> float:
    """Normalizes a 0-100 rating to [0.0, 1.0]."""
    return max(0.0, min(100.0, float(rating))) / 100.0


def _to_finite_float(val: Any) -> Optional[float]:
    """Converts a non-bool value to a finite float, returning None if invalid."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _valid_zone_pair(bot: Any, top: Any) -> Optional[Tuple[float, float]]:
    """Validates an all-or-nothing (sz_bot, sz_top) pair within (0.5, 5.5) ft."""
    bot_f = _to_finite_float(bot)
    top_f = _to_finite_float(top)
    if bot_f is None or top_f is None:
        return None
    if not (SZ_MIN_FT < bot_f < top_f < SZ_MAX_FT):
        return None
    return (bot_f, top_f)


def _resolve_zone_key(raw_name: Any) -> Optional[str]:
    """Maps numeric 1-9 or string zone identifiers to canonical zone names."""
    if raw_name is None or isinstance(raw_name, bool):
        return None
    if isinstance(raw_name, int) and raw_name in _NUMERIC_ZONE_MAP:
        return _NUMERIC_ZONE_MAP[raw_name]
    text = str(raw_name).strip()
    if not text:
        return None
    if text.isdigit() and int(text) in _NUMERIC_ZONE_MAP:
        return _NUMERIC_ZONE_MAP[int(text)]
    return text


def _parse_zone_xwoba(raw_zones: Any) -> Dict[str, float]:
    """Parses explicit zone_xwoba dicts or xwOBA-bearing list entries, preserving 0.0."""
    parsed: Dict[str, float] = {}
    if isinstance(raw_zones, dict):
        for raw_key, raw_val in raw_zones.items():
            val = _to_finite_float(raw_val)
            if val is None:
                continue
            zone_key = _resolve_zone_key(raw_key)
            if zone_key is not None:
                parsed[zone_key] = val
    elif isinstance(raw_zones, list):
        for item in raw_zones:
            if not isinstance(item, dict) or "xwoba" not in item:
                continue
            val = _to_finite_float(item.get("xwoba"))
            if val is None:
                continue
            raw_name = item.get("name")
            if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
                raw_name = item.get("zone")
            zone_key = _resolve_zone_key(raw_name)
            if zone_key is not None:
                parsed[zone_key] = val
    return parsed


def hydrate_fielder_ratings(raw: Dict[str, Any], position: str = "DH") -> Dict[str, float]:
    """
    Hydrates defensive sub-ratings and kinematic envelopes from raw player ratings,
    strictly separating physical locomotion (speed) from defensive skill (fielding).
    """
    speed = _extract_raw_rating(raw, "speed")
    range_rating = _extract_raw_rating(raw, "range")
    fielding = _extract_raw_rating(raw, "fielding")
    reaction_raw = _extract_raw_rating(raw, "reaction")
    route_raw = _extract_raw_rating(raw, "route_efficiency")
    iq_raw = _extract_raw_rating(raw, "baseball_iq")

    fielding_val = float(fielding) if fielding is not None else 50.0
    effective_speed = (
        float(speed)
        if speed is not None
        else (float(range_rating) if range_rating is not None else 50.0)
    )
    is_infield = str(position or "").upper().strip() in _INFIELD_POSITIONS

    derived_range = (
        float(range_rating)
        if range_rating is not None
        else (
            0.80 * fielding_val + 0.20 * effective_speed
            if is_infield
            else 0.60 * fielding_val + 0.40 * effective_speed
        )
    )
    reaction = (
        float(reaction_raw)
        if reaction_raw is not None
        else (0.75 * fielding_val + 0.25 * effective_speed)
    )
    route_rating = (
        float(route_raw)
        if route_raw is not None
        else (0.85 * fielding_val + 0.15 * effective_speed)
    )
    baseball_iq = float(iq_raw) if iq_raw is not None else fielding_val

    return {
        "sprint_speed_fps": 23.0 + 7.5 * _clamp_unit(effective_speed),
        "reaction_delay_s": 0.45 - 0.27 * _clamp_unit(reaction),
        "route_efficiency": 0.86 + 0.135 * _clamp_unit(route_rating),
        "reach_radius_ft": 5.5 + 4.5 * _clamp_unit(derived_range),
        "glove_radius_ft": 3.2 + 2.3 * _clamp_unit(fielding_val),
        "fielding": fielding_val,
        "baseball_iq": baseball_iq,
        "effective_speed": effective_speed,
        "derived_range": derived_range,
        "reaction": reaction,
        "route_rating": route_rating,
    }


class Player:
    """
    Authoritative Domain Model for a Baseball Player (Batter / Pitcher).
    Maintains clean, normalized state decoupled from database storage mechanics.
    """

    def __init__(
        self,
        name: str,
        number: str = "00",
        field_rating: int = 50,
        handedness: Optional[str] = None,
        position: str = "DH",
        id: Optional[int] = None,
        ratings: Optional[Dict[str, float]] = None,
        zones: Optional[Dict[str, float]] = None,
        traits: Optional[List[Dict[str, Any]]] = None,
        vitals: Optional[Dict[str, Any]] = None,
        stats: Optional[List[Dict[str, Any]]] = None,
        pitch_arsenal: Optional[List[Dict[str, Any]]] = None,
        role: Optional[str] = None,
        batting_order: Optional[int] = None,
        roster_status: str = "active",
        season: Optional[int] = None,
        stamina: Optional[float] = None,
        composure: Optional[float] = None,
        arm_slot: Optional[str] = None,
        arm_slot_angle_deg: Optional[float] = None,
        release_point_ft: Optional[Dict[str, float]] = None,
        release_consistency: Optional[float] = None,
        consistency: Optional[float] = None,
        motion_bio: Optional[Dict[str, Any]] = None,
        throws: Optional[str] = None,
        bats: Optional[str] = None,
        team: Optional[str] = None,
        jersey_number: Optional[Any] = None,
        season_stats: Optional[Dict[str, Any]] = None,
        live_game_stats: Optional[Dict[str, Any]] = None,
        sz_bot: Optional[float] = None,
        sz_top: Optional[float] = None,
        zone_xwoba: Optional[Dict[str, float]] = None,
    ):
        self.id = id
        self.name = name
        self.number = str(number if number is not None else (jersey_number or "00"))
        self.field_rating = int(field_rating)
        self.team = team
        self.throws = str(throws or handedness or (vitals.get("throws") if vitals else "R") or "R")
        self.bats = str(bats or (vitals.get("bats") if vitals else "R") or "R")
        self.handedness = handedness or self.throws
        if jersey_number is not None and str(jersey_number).isdigit():
            self.jersey_number: int = int(jersey_number)
        elif str(self.number).isdigit():
            self.jersey_number = int(self.number)
        else:
            self.jersey_number = 0
        self.position = position
        self.role = role
        self.batting_order = batting_order
        self.roster_status = roster_status
        self.season = season

        # Normalized game engine attributes
        self.ratings: Dict[str, float] = ratings or {}
        self.zones: Dict[str, float] = zones or {}
        self.zone_xwoba: Dict[str, float] = _parse_zone_xwoba(zone_xwoba)
        self.sz_bot: Optional[float] = _to_finite_float(sz_bot)
        self.sz_top: Optional[float] = _to_finite_float(sz_top)
        self.traits: List[Dict[str, Any]] = traits or []
        self.vitals: Dict[str, Any] = dict(vitals or {})
        if "throws" not in self.vitals and self.throws:
            self.vitals["throws"] = self.throws
        if "bats" not in self.vitals and self.bats:
            self.vitals["bats"] = self.bats
        if "handedness" not in self.vitals and self.handedness:
            self.vitals["handedness"] = self.handedness
        self.stats: List[Dict[str, Any]] = stats or []
        self.pitch_arsenal: List[Dict[str, Any]] = pitch_arsenal or []
        self.arsenal: List[Dict[str, Any]] = self.pitch_arsenal
        self.season_stats: Dict[str, Any] = dict(season_stats or {})
        self.live_game_stats: Dict[str, Any] = dict(live_game_stats or {})

        # Biomechanical & in-game attributes with sensible fallbacks
        self.stamina: float = float(
            stamina
            if stamina is not None
            else self.get_rating("Stamina", 75.0)
        )
        self.composure: float = float(
            composure
            if composure is not None
            else self.get_rating("Composure", 75.0)
        )
        motion_bio_dict = dict(motion_bio or {})
        self.arm_slot: str = str(
            arm_slot
            or motion_bio_dict.get("arm_slot")
            or "THREE_QUARTERS"
        )
        self.arm_slot_angle_deg: float = float(
            arm_slot_angle_deg
            if arm_slot_angle_deg is not None
            else motion_bio_dict.get("arm_slot_angle_deg", 50.0)
        )
        # +X is the first-base side (catcher's right). A right-handed pitcher
        # releases from the third-base/arm side (negative X); a left-handed
        # pitcher releases from the first-base/arm side (positive X).
        default_release = {
            "x": -1.85 if str(self.handedness or "R").upper().startswith("R") else 1.85,
            "y": 54.5,
            "z": 5.9,
        }
        self.release_point_ft: Dict[str, float] = dict(
            release_point_ft
            or motion_bio_dict.get("release_point_ft")
            or default_release
        )
        self.motion_bio: Dict[str, Any] = {
            "arm_slot": self.arm_slot,
            "arm_slot_angle_deg": self.arm_slot_angle_deg,
            "release_point_ft": self.release_point_ft,
        }
        self.consistency: float = float(
            consistency
            if consistency is not None
            else self.get_rating(
                "Consistency",
                self.get_rating(
                    "consistency",
                    release_consistency if release_consistency is not None else 80.0,
                ),
            )
        )
        self.release_consistency: float = self.consistency
        hydrated = hydrate_fielder_ratings(self.ratings, self.position)
        self._sprint_speed_fps: float = hydrated["sprint_speed_fps"]
        self._reaction_delay_s: float = hydrated["reaction_delay_s"]
        self._route_efficiency: float = hydrated["route_efficiency"]
        self._reach_radius_ft: float = hydrated["reach_radius_ft"]
        self._glove_radius_ft: float = hydrated["glove_radius_ft"]

        if self.is_pitcher:
            if "consistency" not in self.ratings:
                self.ratings["consistency"] = self.consistency
        else:
            synthesized = {
                "range": hydrated["derived_range"],
                "reaction": hydrated["reaction"],
                "route_efficiency": hydrated["route_rating"],
                "baseball_iq": hydrated["baseball_iq"],
                "fielding": hydrated["fielding"],
            }
            for k, val in synthesized.items():
                if self.ratings.get(k) is None:
                    self.ratings[k] = float(val)
            for k in DEFENSIVE_RATING_KEYS:
                if self.ratings.get(k) is None:
                    self.ratings[k] = float(DEFAULT_DEFENSIVE_RATINGS[k])

        self._rebuild_pitch_cache()

    def _rebuild_pitch_cache(self) -> None:
        """Maintains O(1) indexed lookup tables for pitch arsenal retrieval."""
        self._pitch_by_id: Dict[str, Dict[str, Any]] = {}
        self._pitch_by_name: Dict[str, Dict[str, Any]] = {}
        for p in self.pitch_arsenal:
            if isinstance(p, dict):
                pid = p.get("id")
                if pid:
                    self._pitch_by_id[str(pid).upper()] = p
                    self._pitch_by_id[str(pid)] = p
                pname = p.get("name") or p.get("pitch")
                if pname:
                    self._pitch_by_name[str(pname).lower().strip()] = p

    @property
    def is_pitcher(self) -> bool:
        """Determines if the player is a pitcher based on position or arsenal."""
        return self.position in ('SP', 'RP', 'CP', 'P') or len(self.pitch_arsenal) > 0

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "Player":
        """
        Universal factory method to hydrate a Player object from any dictionary payload.
        Handles both database row dictionaries (with unflattened ratings/zones lists)
        and pre-flattened application dictionaries.
        """
        if not raw:
            return cls(name="Unknown")

        vitals = raw.get("vitals") or {}
        if not isinstance(vitals, dict):
            vitals = {}

        # Extract handedness from vitals or direct fields. Pitchers are
        # handed by their throwing arm; position players are handed by their
        # batting side. This matters for left-handed pitchers who bat
        # right-handed (e.g. Sean Manaea).
        position_raw = str(raw.get("position") or "DH").upper()
        arsenal_raw = raw.get("pitch_arsenal") or raw.get("arsenal") or []
        is_pitcher_like = position_raw in ("P", "SP", "RP", "CP") or bool(arsenal_raw)
        throws_raw = raw.get("throws") or vitals.get("throws")
        bats_raw = raw.get("bats") or vitals.get("bats")
        handedness = (
            raw.get("handedness")
            or (throws_raw if is_pitcher_like else bats_raw)
            or throws_raw
            or vitals.get("handedness")
            or bats_raw
        )

        # 1. Normalize ratings: list of dicts or direct map -> Dict[str, float]
        ratings_raw = raw.get("ratings") or {}
        ratings_map: Dict[str, float] = {}
        if isinstance(ratings_raw, list):
            for r in ratings_raw:
                if isinstance(r, dict) and "category" in r:
                    ratings_map[r["category"]] = float(r.get("rating", 50))
        elif isinstance(ratings_raw, dict):
            ratings_map = {k: float(v) for k, v in ratings_raw.items()}

        # 2. Normalize zones: list of dicts or direct map -> Dict[str, float]
        zones_raw = raw.get("zones") or raw.get("hot_zones") or {}
        zones_map: Dict[str, float] = {}
        if isinstance(zones_raw, list):
            for z in zones_raw:
                if isinstance(z, dict):
                    raw_name = z.get("name") or z.get("zone")
                    zone_key = _resolve_zone_key(raw_name) or "heart"

                    slugging = z.get("slugging", z.get("slg"))
                    if slugging is None:
                        multiplier = z.get("slg_multiplier", z.get("multiplier"))
                        if multiplier is not None:
                            try:
                                slugging = 0.400 * float(multiplier)
                            except (TypeError, ValueError):
                                slugging = None
                    if slugging is None:
                        slugging = 0.300
                    zones_map[zone_key] = round(float(slugging), 3)
        elif isinstance(zones_raw, dict):
            zones_map = {k: float(v) for k, v in zones_raw.items()}

        zone_xwoba_raw = raw.get("zone_xwoba")
        if zone_xwoba_raw is not None:
            zone_xwoba_map = _parse_zone_xwoba(zone_xwoba_raw)
        else:
            zone_xwoba_map = {}
            for candidate_key in ("hot_zones", "zones"):
                candidate = raw.get(candidate_key)
                if isinstance(candidate, list):
                    parsed = _parse_zone_xwoba(candidate)
                    if parsed:
                        zone_xwoba_map = parsed
                        break

        # 3. Resolve fielding rating
        field_rating = int(raw.get("field_rating") or ratings_map.get("Fielding", 50))

        # 4. Extract arsenal
        raw_arsenal = raw.get("pitch_arsenal") or raw.get("arsenal") or []
        arsenal = []
        if isinstance(raw_arsenal, list):
            for p in raw_arsenal:
                if isinstance(p, dict):
                    p_copy = dict(p)
                    # Bidirectional command / control_rating aliasing
                    if "command" in p_copy and "control_rating" not in p_copy:
                        p_copy["control_rating"] = p_copy["command"]
                    elif "control_rating" in p_copy and "command" not in p_copy:
                        p_copy["command"] = p_copy["control_rating"]
                    elif "control" in p_copy:
                        if "control_rating" not in p_copy:
                            p_copy["control_rating"] = p_copy["control"]
                        if "command" not in p_copy:
                            p_copy["command"] = p_copy["control"]

                    # Bidirectional spin_rate_rpm / spin_rpm aliasing
                    if "spin_rate_rpm" in p_copy and "spin_rpm" not in p_copy:
                        p_copy["spin_rpm"] = p_copy["spin_rate_rpm"]
                    elif "spin_rpm" in p_copy and "spin_rate_rpm" not in p_copy:
                        p_copy["spin_rate_rpm"] = p_copy["spin_rpm"]

                    if "break_rating" not in p_copy and "break" in p_copy:
                        p_copy["break_rating"] = p_copy["break"]

                    # Ensure tunnel_partners is a list
                    if "tunnel_partners" not in p_copy:
                        p_copy["tunnel_partners"] = []

                    arsenal.append(p_copy)
                else:
                    arsenal.append(p)

        motion_bio = raw.get("motion_bio") or vitals.get("motion_bio") or {}
        if not isinstance(motion_bio, dict):
            motion_bio = {}

        stamina = ratings_map.get("Stamina") or ratings_map.get("stamina") or raw.get("stamina") or vitals.get("stamina")
        composure = ratings_map.get("Composure") or ratings_map.get("composure") or raw.get("composure") or vitals.get("composure")
        consistency = (
            ratings_map.get("consistency")
            or ratings_map.get("Consistency")
            or raw.get("consistency")
            or motion_bio.get("consistency")
            or raw.get("release_consistency")
            or vitals.get("consistency")
            or vitals.get("release_consistency")
        )
        if consistency is not None and "consistency" not in ratings_map:
            ratings_map["consistency"] = float(consistency)
        arm_slot = motion_bio.get("arm_slot") or raw.get("arm_slot") or vitals.get("arm_slot")
        arm_slot_angle_deg = motion_bio.get("arm_slot_angle_deg") or raw.get("arm_slot_angle_deg") or vitals.get("arm_slot_angle_deg")
        release_point_ft = motion_bio.get("release_point_ft") or raw.get("release_point_ft") or vitals.get("release_point_ft") or raw.get("release")

        return cls(
            id=raw.get("id"),
            name=raw.get("name", "Unknown"),
            number=str(raw.get("number") or raw.get("jersey_number") or "00"),
            position=raw.get("position") or raw.get("primary_position") or "DH",
            field_rating=field_rating,
            handedness=handedness,
            ratings=ratings_map,
            zones=zones_map,
            traits=raw.get("traits") if isinstance(raw.get("traits"), list) else [],
            vitals=vitals,
            stats=raw.get("stats") if isinstance(raw.get("stats"), list) else [],
            pitch_arsenal=arsenal,
            role=raw.get("role"),
            batting_order=raw.get("batting_order"),
            roster_status=raw.get("roster_status", "active"),
            season=raw.get("season"),
            stamina=float(stamina) if stamina is not None else None,
            composure=float(composure) if composure is not None else None,
            arm_slot=str(arm_slot) if arm_slot is not None else None,
            arm_slot_angle_deg=float(arm_slot_angle_deg) if arm_slot_angle_deg is not None else None,
            release_point_ft=release_point_ft if isinstance(release_point_ft, dict) else None,
            release_consistency=float(consistency) if consistency is not None else None,
            consistency=float(consistency) if consistency is not None else None,
            motion_bio=motion_bio if motion_bio else None,
            throws=raw.get("throws") or vitals.get("throws"),
            bats=raw.get("bats") or vitals.get("bats"),
            team=raw.get("team") or vitals.get("team"),
            jersey_number=raw.get("jersey_number"),
            season_stats=raw.get("season_stats"),
            live_game_stats=raw.get("live_game_stats"),
            sz_bot=raw.get("sz_bot"),
            sz_top=raw.get("sz_top"),
            zone_xwoba=zone_xwoba_map,
        )

    @classmethod
    def from_db(cls, raw: Dict[str, Any]) -> "Player":
        """Maintains backward compatibility with db.py calls."""
        return cls.from_dict(raw)

    def to_dict(self) -> Dict[str, Any]:
        """Serializes hydrated Player object into a clean dictionary representation."""
        return {
            "id": self.id,
            "name": self.name,
            "number": self.number,
            "jersey_number": self.jersey_number,
            "position": self.position,
            "field_rating": self.field_rating,
            "handedness": self.handedness,
            "throws": self.throws,
            "bats": self.bats,
            "team": self.team or self.vitals.get("team"),
            "is_pitcher": self.is_pitcher,
            "role": self.role,
            "batting_order": self.batting_order,
            "roster_status": self.roster_status,
            "season": self.season,
            "stamina": self.stamina,
            "composure": self.composure,
            "consistency": self.consistency,
            "release_consistency": self.release_consistency,
            "motion_bio": dict(self.motion_bio),
            "arm_slot": self.arm_slot,
            "arm_slot_angle_deg": self.arm_slot_angle_deg,
            "release_point_ft": dict(self.release_point_ft),
            "ratings": dict(self.ratings),
            "zones": dict(self.zones),
            "zone_xwoba": dict(self.zone_xwoba),
            "sz_bot": self.sz_bot,
            "sz_top": self.sz_top,
            "traits": list(self.traits),
            "vitals": dict(self.vitals),
            "stats": list(self.stats),
            "pitch_arsenal": list(self.pitch_arsenal),
            "arsenal": list(self.pitch_arsenal),
            "season_stats": dict(self.season_stats),
            "live_game_stats": dict(self.live_game_stats),
        }

    def get_pitch_fast(self, identifier: str) -> Optional[Dict[str, Any]]:
        """Instant O(1) lookup by pitch ID (e.g. '4SFB') or name."""
        if not identifier:
            return None
        clean = str(identifier).strip()
        p = self._pitch_by_id.get(clean) or self._pitch_by_id.get(clean.upper())
        if p is not None:
            return p
        return self._pitch_by_name.get(clean.lower())

    def get_rating(self, category: str, default: float = 50.0) -> float:
        """
        Safely fetch a player attribute rating with fallback.
        Supports exact key, case-insensitive match, and Statcast key aliases
        (e.g. 'Velocity' <-> 'velocity_rating', 'Break' <-> 'break_rating').
        """
        if category in self.ratings:
            return float(self.ratings[category])

        clean_cat = category.lower().strip().replace(" ", "_")
        candidates = {
            clean_cat,
            f"{clean_cat}_rating",
            clean_cat.replace("_rating", ""),
        }
        if "strength" in clean_cat:
            candidates.add("arm_strength")

        for k, v in self.ratings.items():
            clean_k = k.lower().strip().replace(" ", "_")
            if clean_k in candidates:
                return float(v)

        return float(default)

    def get_defensive_rating(self, key: str) -> float:
        """
        Safely fetch a defensive attribute rating (0-99).
        Falls back to DEFAULT_DEFENSIVE_RATINGS[key] (65.0) if unseeded.
        """
        default = DEFAULT_DEFENSIVE_RATINGS.get(key, 65.0)
        return self.get_rating(key, default)

    def get_reaction_time_s(self) -> float:
        """Returns cached reaction start delay (s) in [0.18s, 0.45s]."""
        return self._reaction_delay_s

    def get_sprint_speed_fps(self) -> float:
        """Returns cached top sprint speed (ft/s) in [23.0, 30.5 ft/s]."""
        return self._sprint_speed_fps

    def get_route_efficiency(self) -> float:
        """Returns cached route path linearity in [0.86, 0.995]."""
        return self._route_efficiency

    def get_reach_radius_ft(self) -> float:
        """Returns cached extended reach/dive radius (ft) in [5.5, 10.0 ft]."""
        return self._reach_radius_ft

    def get_glove_radius_ft(self) -> float:
        """Returns cached standing catch window reach (ft) in [3.2, 5.5 ft]."""
        return self._glove_radius_ft

    def get_glove_range_ft(self) -> float:
        """Fielder object property: lateral catch window radius in feet."""
        return self.get_glove_radius_ft()

    @property
    def glove_range(self) -> float:
        """Property alias for glove reach radius in feet."""
        return self.get_glove_range_ft()

    def get_max_vertical_reach_ft(self) -> float:
        """
        Calculates maximum vertical leaping reach envelope (feet).
        Combines standing overhead reach (derived from height) with
        vertical leap potential (derived from athleticism/range rating).
        """
        height_in = self.get_height_inches()
        h_ft = (height_in / 12.0) if height_in is not None else 6.0
        # Standing two-arm overhead reach is approximately 1.33x body height
        standing_reach_ft = h_ft * 1.33
        # Vertical leaping reach: [1.0 ft, 2.5 ft] based on range/athleticism
        range_rating = max(0.0, min(99.0, self.get_defensive_rating("range")))
        vertical_leap_ft = 1.0 + (range_rating / 100.0) * 1.5
        return round(standing_reach_ft + vertical_leap_ft, 2)

    def get_transfer_time_s(self) -> float:
        """Translates 0-99 transfer_speed rating to glove-to-hand time: [0.45s, 0.85s]."""
        rating = max(0.0, min(99.0, self.get_defensive_rating("transfer_speed")))
        return 0.85 - (rating / 100.0) * 0.40

    def get_throw_speed_mph(self) -> float:
        """Translates 0-99 arm_strength rating to max throwing velocity: [70, 102 mph]."""
        rating = max(0.0, min(99.0, self.get_defensive_rating("arm_strength")))
        return 70.0 + (rating / 100.0) * 32.0

    def get_height_inches(self) -> Optional[int]:
        """Parses player height in inches from vitals (e.g. 6'2\", 6-2, or integer)."""
        raw = self.vitals.get("height") if self.vitals else None
        if raw is None:
            return None
        if isinstance(raw, (int, float)):
            return int(raw)
        s = str(raw).strip().replace('"', '').replace("''", '')
        if s.isdigit():
            return int(s)
        import re
        match = re.match(r"^(\d+)\s*['\-]\s*(\d+)$", s)
        if match:
            feet = int(match.group(1))
            inches = int(match.group(2))
            return feet * 12 + inches
        return None

    def get_strike_zone_bounds(self) -> Tuple[float, float]:
        """
        Resolves per-batter (sz_bot, sz_top) in feet using all-or-nothing pairs:
        (1) explicit (sz_bot, sz_top) -> (2) vitals strike_zone_bottom/top ->
        (3) height_in * (0.270, 0.535) in ft -> (4) (1.50, 3.50) ft.
        """
        explicit_pair = _valid_zone_pair(self.sz_bot, self.sz_top)
        if explicit_pair is not None:
            return explicit_pair

        if self.vitals:
            vitals_pair = _valid_zone_pair(
                self.vitals.get("strike_zone_bottom"),
                self.vitals.get("strike_zone_top"),
            )
            if vitals_pair is not None:
                return vitals_pair

        height_in = self.get_height_inches()
        if height_in is not None and height_in > 0:
            height_ft = height_in / 12.0
            height_pair = _valid_zone_pair(
                round(height_ft * SZ_BOT_HEIGHT_RATIO, 3),
                round(height_ft * SZ_TOP_HEIGHT_RATIO, 3),
            )
            if height_pair is not None:
                return height_pair

        return (DEFAULT_SZ_BOT, DEFAULT_SZ_TOP)

    def check_position_gates(self, position: str) -> Tuple[bool, float, List[str]]:
        """
        Evaluates minimum gate thresholds for a defensive position.
        Returns: (passed: bool, penalty: float, reasons: List[str])
        """
        pos = position.upper().strip()
        penalty = 0.0
        reasons: List[str] = []

        if pos == "1B":
            height = self.get_height_inches()
            fielding = self.get_defensive_rating("fielding")
            # Gate: Height >= 6'2" (74 inches) OR Fielding >= 65
            if not ((height is not None and height >= 74) or fielding >= 65.0):
                penalty += 10.0
                reasons.append("1B requires height >= 6'2\" or fielding >= 65.0")
            return (len(reasons) == 0, penalty, reasons)

        gates = POSITION_GATES.get(pos, [])
        for attr, min_val, pen in gates:
            val = self.get_defensive_rating(attr)
            if val < min_val:
                penalty += pen
                reasons.append(f"{pos} requires {attr} >= {min_val} (actual: {val:.1f})")

        return (len(reasons) == 0, penalty, reasons)

    def calculate_position_rating(self, position: str, games_at_position: int = 200) -> float:
        """
        Calculates composite positional defense rating (0-99) factoring in
        position weights, minimum gate penalties, and games-played experience.
        """
        pos = position.upper().strip()
        weights = POSITION_WEIGHTS.get(pos)
        if not weights:
            return max(1.0, min(99.0, self.get_defensive_rating("fielding")))

        composite = sum(self.get_defensive_rating(attr) * weight for attr, weight in weights.items())
        _, penalty, _ = self.check_position_gates(pos)
        post_penalty = composite - penalty

        experience_factor = 0.65 + 0.35 * min(1.0, max(0.0, float(games_at_position)) / 200.0)
        curr_rating = post_penalty * experience_factor
        return round(max(1.0, min(99.0, curr_rating)), 1)

    def has_trait(self, trait_name: str) -> bool:
        """Check if a player possesses a specific badge or trait."""
        return any(t.get("name") == trait_name for t in self.traits if isinstance(t, dict))

    def get_pitch(self, pitch_name: str) -> Optional[Dict[str, Any]]:
        """Fetch pitch details from the player's pitch arsenal by pitch name."""
        clean = pitch_name.lower().strip()
        for p in self.pitch_arsenal:
            if isinstance(p, dict):
                p_name = (p.get("pitch") or p.get("name") or "").lower().strip()
                if p_name == clean:
                    return p
        return None

    def __repr__(self) -> str:
        role = "Pitcher" if self.is_pitcher else "Batter"
        return f"<Player #{self.number} {self.name} ({self.position} - {role})>"