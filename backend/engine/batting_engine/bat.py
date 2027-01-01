"""
Unified Bat Physics & Analytical Pitch-Path Solver.

Port of the frontend bat-ball swept-cylinder contact math (`battingMath.ts`)
and power-law pitch-flight model (`pitchPath.ts`), parameterized by
`InGameBatterRatings` so both simulation and interactive gameplay share the
exact same bat model.
"""

from dataclasses import dataclass
import math
from typing import Any, Dict, Optional, Tuple

from backend.engine.batting_engine.batter_info.batters import InGameBatterRatings
from backend.engine.pitch_break_power import (
    delivery_break_power,
    normalize_break_power,
)

GRAVITY = 32.174
MPH_TO_FPS = 1.46667

BALL_RADIUS_FT = 0.121
BAT_LENGTH_FT = 2.75
BAT_SWEET_SPOT_FT = 2.15
BAT_CONTACT_ANGLE_RAD = (20.0 * math.pi) / 180.0

SWING_SWEEP_S = 0.050
SWING_FOLLOW_S = 0.050
SWING_SPAN_MIN_RAD = 2.4
SWING_SPAN_MAX_RAD = 4.0
TANGENTIAL_TRANSFER = 0.25

BAT_SECTIONS: Tuple[Dict[str, float], ...] = (
    {"offset": 0.0, "length": 0.55, "radiusStart": 0.038, "radiusEnd": 0.038},
    {"offset": 0.55, "length": 0.6, "radiusStart": 0.038, "radiusEnd": 0.095},
    {"offset": 1.15, "length": 1.3, "radiusStart": 0.095, "radiusEnd": 0.095},
    {"offset": 2.45, "length": 0.3, "radiusStart": 0.095, "radiusEnd": 0.085},
)

Vec3 = Tuple[float, float, float]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _piecewise(value: float, points: Tuple[Tuple[float, float], ...]) -> float:
    if value <= points[0][0]:
        return points[0][1]
    for i in range(1, len(points)):
        x1, y1 = points[i]
        if value <= x1:
            x0, y0 = points[i - 1]
            t = (value - x0) / max(1e-6, x1 - x0)
            return _lerp(y0, y1, t)
    return points[-1][1]


def bat_radius_at(offset_ft: float, sections: Tuple[Dict[str, float], ...] = BAT_SECTIONS) -> float:
    """Returns bat radius in feet at `offset_ft` from the handle."""
    r = _clamp(offset_ft, 0.0, BAT_LENGTH_FT)
    for section in sections:
        end = section["offset"] + section["length"]
        if r <= end:
            t = _clamp((r - section["offset"]) / max(1e-6, section["length"]), 0.0, 1.0)
            return _lerp(section["radiusStart"], section["radiusEnd"], t)
    return sections[-1]["radiusEnd"]


def sweet_spot_factor(offset_ft: float) -> float:
    """Trampoline effect along the bat: weak at the handle, peak at the sweet spot."""
    return _piecewise(
        _clamp(offset_ft, 0.0, BAT_LENGTH_FT),
        (
            (0.0, 0.25),
            (0.5, 0.45),
            (1.5, 0.8),
            (BAT_SWEET_SPOT_FT, 1.0),
            (2.45, 0.95),
            (BAT_LENGTH_FT, 0.7),
        ),
    )


def _closest_point_on_segment(point: Vec3, start: Vec3, end: Vec3) -> Tuple[Vec3, float]:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dz = end[2] - start[2]
    length_sq = dx * dx + dy * dy + dz * dz
    if length_sq < 1e-9:
        return start, 0.0
    t = _clamp(
        ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy + (point[2] - start[2]) * dz)
        / length_sq,
        0.0,
        1.0,
    )
    return (start[0] + dx * t, start[1] + dy * t, start[2] + dz * t), t


@dataclass(frozen=True)
class BatSpec:
    """Physical and timing profile of a batter's bat derived from ratings."""

    batter_side: str
    swing_speed_factor: float
    restitution_base: float
    restitution_sweet: float
    contact_tolerance_ft: float
    dwell_s: float
    sweep_s: float = SWING_SWEEP_S
    follow_s: float = SWING_FOLLOW_S
    bat_length_ft: float = BAT_LENGTH_FT
    sweet_spot_ft: float = BAT_SWEET_SPOT_FT
    contact_angle_rad: float = BAT_CONTACT_ANGLE_RAD
    sections: Tuple[Dict[str, float], ...] = BAT_SECTIONS

    @classmethod
    def from_ratings(cls, ratings: InGameBatterRatings) -> "BatSpec":
        """Builds a `BatSpec` from a batter's in-game adjusted ratings."""
        batter_side = "L" if str(ratings.batter_side).upper().startswith("L") else "R"
        power_u = _clamp(ratings.power, 0.0, 100.0) / 100.0
        contact_u = _clamp(ratings.effective_contact, 0.0, 100.0) / 100.0
        vision_u = _clamp(ratings.vision, 0.0, 100.0) / 100.0

        return cls(
            batter_side=batter_side,
            swing_speed_factor=0.97 + 0.28 * power_u,
            restitution_base=0.04 + 0.03 * power_u,
            restitution_sweet=0.13 + 0.05 * power_u,
            contact_tolerance_ft=0.05 + 0.06 * contact_u,
            dwell_s=0.065 + 0.030 * vision_u,
            sweep_s=SWING_SWEEP_S,
            follow_s=SWING_FOLLOW_S,
        )

    def to_dict(self) -> Dict[str, Any]:
        """Serializes the bat specification to a JSON-compatible dictionary."""
        return {
            "batter_side": self.batter_side,
            "swing_speed_factor": self.swing_speed_factor,
            "restitution_base": self.restitution_base,
            "restitution_sweet": self.restitution_sweet,
            "contact_tolerance_ft": self.contact_tolerance_ft,
            "dwell_s": self.dwell_s,
            "sweep_s": self.sweep_s,
            "follow_s": self.follow_s,
            "bat_length_ft": self.bat_length_ft,
            "sweet_spot_ft": self.sweet_spot_ft,
            "contact_angle_rad": self.contact_angle_rad,
            "sections": [dict(s) for s in self.sections],
        }


@dataclass(frozen=True)
class SwingInput:
    """Normalized swing parameters shared by interactive UI and AI batters."""

    aim_x: float
    aim_y: float
    timing_offset_ms: float = 0.0
    charge: float = 0.5
    approach: str = "AUTO"
    intended_tier: Optional[str] = None

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Optional["SwingInput"]:
        """Parses and clamps a raw swing dict; returns None on invalid/non-finite inputs."""
        if not isinstance(raw, dict):
            return None
        raw_timing = raw.get("timing_offset_ms")
        raw_charge = raw.get("charge")
        if any(
            isinstance(v, bool)
            for v in (raw.get("aim_x"), raw.get("aim_y"), raw_timing, raw_charge)
        ):
            return None
        try:
            aim_x = float(raw["aim_x"])
            aim_y = float(raw["aim_y"])
            timing_offset_ms = 0.0 if raw_timing is None else float(raw_timing)
            charge = 0.5 if raw_charge is None else float(raw_charge)
        except (KeyError, TypeError, ValueError):
            return None

        if not all(math.isfinite(v) for v in (aim_x, aim_y, timing_offset_ms, charge)):
            return None

        approach = str(raw.get("approach") or "AUTO")
        raw_tier = raw.get("intended_tier")
        intended_tier = str(raw_tier) if raw_tier is not None else None

        return cls(
            aim_x=_clamp(aim_x, -3.5, 3.5),
            aim_y=_clamp(aim_y, 1.0, 5.0),
            timing_offset_ms=_clamp(timing_offset_ms, -150.0, 150.0),
            charge=_clamp(charge, 0.0, 1.0),
            approach=approach,
            intended_tier=intended_tier,
        )


BACKSPIN_MIN_RPM = -3500.0
BACKSPIN_MAX_RPM = 5000.0
SIDESPIN_MIN_RPM = -3000.0
SIDESPIN_MAX_RPM = 3000.0


def _clamp_single_spin(value: Optional[float], low: float, high: float) -> Optional[float]:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return _clamp(number, low, high)


def clamp_spin_rpm(
    backspin_rpm: Optional[float],
    sidespin_rpm: Optional[float],
) -> Tuple[Optional[float], Optional[float]]:
    """
    Normalizes and clamps optional batted-ball spin rates in RPM.

    Sign conventions:
    - backspin_rpm > 0: backspin (Magnus lift/carry); < 0: topspin (sink)
    - sidespin_rpm > 0: slice/fade toward +x (RF); < 0: hook/draw toward -x (LF)
    """
    return (
        _clamp_single_spin(backspin_rpm, BACKSPIN_MIN_RPM, BACKSPIN_MAX_RPM),
        _clamp_single_spin(sidespin_rpm, SIDESPIN_MIN_RPM, SIDESPIN_MAX_RPM),
    )


@dataclass(frozen=True)
class BatContactResult:
    """Outcome of resolving a swing against a pitch path."""

    contacted: bool
    exit_velocity_mph: Optional[float]
    launch_angle_deg: Optional[float]
    spray_angle_deg: Optional[float]
    contact_offset_ft: Optional[float]
    bat_speed_mph: Optional[float]
    contact_tier: str
    backspin_rpm: Optional[float] = None
    sidespin_rpm: Optional[float] = None


@dataclass(frozen=True)
class PitchPath:
    """Analytical power-law pitch trajectory matching `pitchPath.ts`."""

    release: Vec3
    plate: Vec3
    pfx: Tuple[float, float]
    flight_time: float
    break_power: float = 2.0


def _duration_of(path: PitchPath) -> float:
    return max(path.flight_time, 0.01)


def _initial_vertical_velocity(path: PitchPath) -> float:
    duration = _duration_of(path)
    baseline_y = path.plate[1] - path.pfx[1]
    return (baseline_y - path.release[1] + 0.5 * GRAVITY * duration * duration) / duration


_DELIVERY_NUMERIC_DEFAULTS: Dict[str, float] = {
    "realized_x": 0.0,
    "realized_z": 2.5,
    "pitch_effectiveness": 80.0,
    "velocity_mph": 93.0,
    "horizontal_break_in": 0.0,
    "induced_vertical_break_in": 0.0,
}


def sanitize_delivery_for_bat(delivery: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Returns a shallow copy of `delivery` with numeric fields safe for `Bat.resolve_swing`."""
    raw = dict(delivery or {})
    for key, default in _DELIVERY_NUMERIC_DEFAULTS.items():
        if raw.get(key) is None:
            raw[key] = default
    if raw.get("release_speed_mph") is None:
        raw["release_speed_mph"] = raw["velocity_mph"]
    return raw


def build_pitch_path(delivery: Dict[str, Any], pitcher_hand: str = "R") -> PitchPath:
    """Constructs a `PitchPath` from a pitching delivery dictionary."""
    speed_mph = float(delivery.get("release_speed_mph") or delivery.get("velocity_mph") or 93.0)
    flight_time = max(0.01, 59.5 / (speed_mph * 1.4667))

    hb_in = float(delivery.get("horizontal_break_in") or 0.0)
    ivb_in = float(delivery.get("induced_vertical_break_in") or 0.0)
    p_hand = "L" if str(pitcher_hand).upper().startswith("L") else "R"
    pfx_x = (-hb_in if p_hand == "L" else hb_in) / 12.0
    pfx_z = ivb_in / 12.0

    rel = (
        delivery.get("release_point_ft")
        or delivery.get("release_point")
        or delivery.get("release")
    )
    if isinstance(rel, dict) and all(k in rel for k in ("x", "y", "z")):
        release: Vec3 = (float(rel["x"]), float(rel["z"]), -float(rel["y"]))
    else:
        release = (1.85, 5.9, -54.6) if p_hand == "L" else (-1.85, 5.9, -54.6)

    raw_x = delivery.get("realized_x")
    raw_z = delivery.get("realized_z")
    plate: Vec3 = (
        0.0 if raw_x is None else float(raw_x),
        2.5 if raw_z is None else float(raw_z),
        0.0,
    )
    return PitchPath(
        release=release,
        plate=plate,
        pfx=(pfx_x, pfx_z),
        flight_time=flight_time,
        break_power=delivery_break_power(delivery),
    )


def pitch_point_at(time_s: float, path: PitchPath, clamp_time: bool = True) -> Vec3:
    """Returns the ball's 3D position (ft) at `time_s` along `path`."""
    duration = _duration_of(path)
    raw_u = time_s / duration
    u = _clamp(raw_u, 0.0, 1.0) if clamp_time else max(0.0, raw_u)
    t = _clamp(time_s, 0.0, duration) if clamp_time else max(0.0, time_s)
    target_x = path.plate[0] - path.pfx[0]
    initial_vy = _initial_vertical_velocity(path)
    break_power = normalize_break_power(path.break_power)
    break_u = u ** break_power

    return (
        path.release[0] + (target_x - path.release[0]) * u + path.pfx[0] * break_u,
        path.release[1] + initial_vy * t - 0.5 * GRAVITY * t * t + path.pfx[1] * break_u,
        path.release[2] + (path.plate[2] - path.release[2]) * u,
    )


def pitch_velocity_at(time_s: float, path: PitchPath, clamp_time: bool = True) -> Vec3:
    """Returns the ball's 3D velocity (ft/s) at `time_s` along `path`."""
    duration = _duration_of(path)
    raw_u = time_s / duration
    u = _clamp(raw_u, 0.0, 1.0) if clamp_time else max(0.0, raw_u)
    t = _clamp(time_s, 0.0, duration) if clamp_time else max(0.0, time_s)
    target_x = path.plate[0] - path.pfx[0]
    initial_vy = _initial_vertical_velocity(path)
    break_power = normalize_break_power(path.break_power)
    break_velocity = break_power * (u ** (break_power - 1.0))

    return (
        (target_x - path.release[0]) / duration + (break_velocity * path.pfx[0]) / duration,
        initial_vy - GRAVITY * t + (break_velocity * path.pfx[1]) / duration,
        (path.plate[2] - path.release[2]) / duration,
    )


def _bat_axis_direction(yaw: float, side_sign: float) -> Vec3:
    return (side_sign * math.cos(yaw), 0.0, -math.sin(yaw))


def _aim_pivot(aim: Vec3, yaw: float, offset_ft: float, side_sign: float) -> Vec3:
    d = _bat_axis_direction(yaw, side_sign)
    return (
        aim[0] - d[0] * offset_ft,
        aim[1],
        aim[2] - d[2] * offset_ft,
    )


def _swing_span(charge: float) -> float:
    return SWING_SPAN_MIN_RAD + _clamp(charge, 0.0, 1.0) * (SWING_SPAN_MAX_RAD - SWING_SPAN_MIN_RAD)


def _swing_yaw_at(elapsed_s: float, charge: float, spec: BatSpec) -> float:
    span = _swing_span(charge)
    half = span / 2.0
    if elapsed_s < spec.sweep_s:
        return spec.contact_angle_rad - half + half * (_clamp(elapsed_s, 0.0, spec.sweep_s) / spec.sweep_s)
    if elapsed_s < spec.sweep_s + spec.dwell_s:
        return spec.contact_angle_rad
    follow_t = (elapsed_s - spec.sweep_s - spec.dwell_s) / max(1e-6, spec.follow_s)
    return spec.contact_angle_rad + half * _clamp(follow_t, 0.0, 1.0)


def _classify_contact_tier(ev_mph: float, la_deg: float) -> str:
    if ev_mph >= 98.0 and 12.0 <= la_deg <= 34.0:
        return "BARREL"
    if ev_mph >= 88.0:
        return "SOLID"
    return "WEAK"


class Bat:
    """Unified bat instance that resolves swings against an analytical pitch path."""

    def __init__(self, spec: BatSpec, zone_xwoba: Dict[str, float]) -> None:
        self.spec = spec
        self.zone_xwoba = dict(zone_xwoba or {})

    @classmethod
    def from_ratings(cls, ratings: InGameBatterRatings) -> "Bat":
        """Creates a `Bat` from a batter's `InGameBatterRatings`."""
        return cls(spec=BatSpec.from_ratings(ratings), zone_xwoba=ratings.zone_xwoba)

    def resolve_swing(
        self,
        delivery: Dict[str, Any],
        swing: SwingInput,
        *,
        actual_zone_name: str = "heart",
        pitcher_hand: str = "R",
    ) -> BatContactResult:
        """Sweeps the bat cylinder through the swing window and returns contact physics."""
        from backend.engine.pitching_engine.pitcher_info.pitch_effectiveness import (
            apply_effectiveness_to_exit_velocity,
        )

        path = build_pitch_path(delivery, pitcher_hand=pitcher_hand)
        spec = self.spec
        side_sign = 1.0 if spec.batter_side == "R" else -1.0

        pivot = _aim_pivot(
            (swing.aim_x, swing.aim_y, 0.0),
            spec.contact_angle_rad,
            spec.sweet_spot_ft,
            side_sign,
        )

        total_s = spec.sweep_s + spec.dwell_s + spec.follow_s
        t_center = path.flight_time + swing.timing_offset_ms / 1000.0
        t_start = t_center - (spec.sweep_s + spec.dwell_s / 2.0)
        angular_vel = (_swing_span(swing.charge) / (2.0 * spec.sweep_s)) * spec.swing_speed_factor

        def _sample_at(elapsed_s: float) -> Tuple[float, float, Vec3, Vec3, Vec3, float]:
            t_s = t_start + elapsed_s
            yaw_s = _swing_yaw_at(elapsed_s, swing.charge, spec)
            d_s = _bat_axis_direction(yaw_s, side_sign)
            axis_end_s: Vec3 = (
                pivot[0] + d_s[0] * spec.bat_length_ft,
                pivot[1],
                pivot[2] + d_s[2] * spec.bat_length_ft,
            )
            ball_pos_s = pitch_point_at(t_s, path, clamp_time=False)
            closest_s, seg_t_s = _closest_point_on_segment(ball_pos_s, pivot, axis_end_s)
            offset_s = seg_t_s * spec.bat_length_ft
            radius_s = bat_radius_at(offset_s, spec.sections)
            dx_s = ball_pos_s[0] - closest_s[0]
            dy_s = ball_pos_s[1] - closest_s[1]
            dz_s = ball_pos_s[2] - closest_s[2]
            dist_s = math.sqrt(dx_s * dx_s + dy_s * dy_s + dz_s * dz_s)
            clearance_s = dist_s - (BALL_RADIUS_FT + radius_s + spec.contact_tolerance_ft)
            return clearance_s, dist_s, (dx_s, dy_s, dz_s), closest_s, ball_pos_s, offset_s

        dt = 1.0 / 240.0
        steps = max(1, int(math.ceil(total_s / dt)))
        prev_valid_elapsed: Optional[float] = None
        prev_clearance: Optional[float] = None

        for step in range(steps + 1):
            elapsed = min(total_s, step * dt)
            t = t_start + elapsed
            if t < 0.0 or t > path.flight_time + 0.20:
                prev_valid_elapsed = None
                prev_clearance = None
                continue

            clearance, dist, delta_vec, closest_pt, _ball_pos, offset = _sample_at(elapsed)
            if clearance > 0.0:
                prev_valid_elapsed = elapsed
                prev_clearance = clearance
                continue

            # Refine first-contact boundary via bisection to eliminate step-phase aliasing
            # and avoid degenerate dist == 0.0 centerline normals.
            hit_elapsed = elapsed
            if prev_valid_elapsed is not None and prev_clearance is not None and prev_clearance > 0.0:
                lo = prev_valid_elapsed
                hi = elapsed
                for _ in range(16):
                    mid = 0.5 * (lo + hi)
                    c_mid, *_ = _sample_at(mid)
                    if c_mid > 0.0:
                        lo = mid
                    else:
                        hi = mid
                hit_elapsed = hi
                clearance, dist, delta_vec, closest_pt, _ball_pos, offset = _sample_at(hit_elapsed)

            t_hit = t_start + hit_elapsed
            dx, dy, dz = delta_vec

            if dist > 1e-6:
                normal: Vec3 = (dx / dist, dy / dist, dz / dist)
            else:
                normal = (0.0, 0.0, -1.0)

            r_x = closest_pt[0] - pivot[0]
            r_z = closest_pt[2] - pivot[2]
            bat_vel: Vec3 = (
                side_sign * angular_vel * r_z,
                0.0,
                -side_sign * angular_vel * r_x,
            )

            ball_vel = pitch_velocity_at(t_hit, path, clamp_time=False)
            rel_x = ball_vel[0] - bat_vel[0]
            rel_y = ball_vel[1] - bat_vel[1]
            rel_z = ball_vel[2] - bat_vel[2]
            v_normal = rel_x * normal[0] + rel_y * normal[1] + rel_z * normal[2]
            if v_normal >= 0.0:
                prev_valid_elapsed = None
                prev_clearance = None
                continue

            sweet = sweet_spot_factor(offset)
            restitution = spec.restitution_base + spec.restitution_sweet * sweet
            bat_normal = bat_vel[0] * normal[0] + bat_vel[1] * normal[1] + bat_vel[2] * normal[2]
            bat_tan_x = bat_vel[0] - normal[0] * bat_normal
            bat_tan_y = bat_vel[1] - normal[1] * bat_normal
            bat_tan_z = bat_vel[2] - normal[2] * bat_normal

            exit_x = ball_vel[0] - (1.0 + restitution) * v_normal * normal[0] + TANGENTIAL_TRANSFER * sweet * bat_tan_x
            exit_y = ball_vel[1] - (1.0 + restitution) * v_normal * normal[1] + TANGENTIAL_TRANSFER * sweet * bat_tan_y
            exit_z = ball_vel[2] - (1.0 + restitution) * v_normal * normal[2] + TANGENTIAL_TRANSFER * sweet * bat_tan_z

            # Steep undercut pop-ups (ball grazes top of barrel): damp horizontal carry
            # and glancing vertical energy so pop-ups can land in the catcher's zone.
            if normal[1] > 0.65:
                horiz_damp = max(0.06, 1.0 - 4.2 * (normal[1] - 0.65))
                exit_x *= horiz_damp
                exit_z *= horiz_damp
                if normal[1] > 0.72:
                    vert_damp = max(0.60, 1.0 - 1.8 * (normal[1] - 0.72))
                    exit_y *= vert_damp

            speed_fps = math.sqrt(exit_x * exit_x + exit_y * exit_y + exit_z * exit_z)
            horiz_fps = math.sqrt(exit_x * exit_x + exit_z * exit_z)
            bat_speed_fps = math.sqrt(bat_vel[0] * bat_vel[0] + bat_vel[2] * bat_vel[2])

            raw_xwoba = self.zone_xwoba.get(actual_zone_name)
            xwoba = 0.315 if raw_xwoba is None else float(raw_xwoba)
            zone_mult = 1.0 + (xwoba - 0.315) * 0.45
            raw_ev_mph = (speed_fps / MPH_TO_FPS) * zone_mult
            raw_eff = delivery.get("pitch_effectiveness")
            eff = 80.0 if raw_eff is None else float(raw_eff)
            ev_floor = 35.0 if normal[1] > 0.72 else 45.0
            ev_mph = _clamp(apply_effectiveness_to_exit_velocity(raw_ev_mph, eff), ev_floor, 122.0)

            la_deg = _clamp(math.degrees(math.atan2(exit_y, horiz_fps)), -25.0, 88.0)
            spray_deg = _clamp(math.degrees(math.atan2(exit_x, -exit_z)), -180.0, 180.0)
            tier = _classify_contact_tier(ev_mph, la_deg)
            bat_speed_mph_val = bat_speed_fps / MPH_TO_FPS
            raw_backspin = max(-1200.0, 3200.0 * normal[1] + 24.0 * la_deg)
            raw_sidespin = math.sin(math.radians(spray_deg)) * (700.0 + 14.0 * bat_speed_mph_val)
            backspin_rpm, sidespin_rpm = clamp_spin_rpm(raw_backspin, raw_sidespin)

            return BatContactResult(
                contacted=True,
                exit_velocity_mph=round(ev_mph, 1),
                launch_angle_deg=round(la_deg, 1),
                spray_angle_deg=round(spray_deg, 1),
                contact_offset_ft=round(offset, 3),
                bat_speed_mph=round(bat_speed_mph_val, 1),
                contact_tier=tier,
                backspin_rpm=None if backspin_rpm is None else round(backspin_rpm, 1),
                sidespin_rpm=None if sidespin_rpm is None else round(sidespin_rpm, 1),
            )

        return BatContactResult(
            contacted=False,
            exit_velocity_mph=None,
            launch_angle_deg=None,
            spray_angle_deg=None,
            contact_offset_ft=None,
            bat_speed_mph=None,
            contact_tier="WHIFF",
        )
