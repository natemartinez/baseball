"""
Continuous Flight-to-Roll Trajectory & 3D Fielder Intercept Solver.

Unifies calibrated projectile in-air flight with Dr. Alan Nathan's hop and turf
friction rolling deceleration into a continuous trajectory [x(t), y(t), z(t)],
evaluating dynamic 3D fielder pursuit and catch classification.
"""

from dataclasses import dataclass
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.engine.game_engine.fielding_logic import ActiveDefense, FielderState
from backend.engine.game_engine.physics.ball_flight import (
    CONTACT_HEIGHT_FT,
    GROUND_LAUNCH_ANGLE,
    MAX_GROUND_DISTANCE_FT,
    _clamp,
    _sample_air_at_time,
    _sample_ground_at_time,
    fence_distance_for_spray,
    ground_transit_time,
    solve_air_motion,
    solve_ground_motion,
)


@dataclass
class InterceptResult:
    fielded: bool
    fielder_id: Optional[str]
    fielder_name: Optional[str]
    fielding_type: str
    s_intercept: float
    t_intercept: float
    intercept_x: float
    intercept_y: float
    intercept_z: float
    fielder_start: Optional[Tuple[float, float]]
    samples: List[List[float]]
    chase_speed_fps: float = 27.0


def _build_air_to_ground_flight(
    ev: float,
    launch: float,
    spray: float,
    contact_h: float,
) -> Dict[str, Any]:
    """Connects airborne projectile kinematics with landing ground bounce and rollout."""
    air = solve_air_motion(ev, launch, contact_h)
    t_hang = air["t_hang"]
    d_landing = air["d_landing"]
    v_impact_xy = air["v_impact_xy"]
    v_impact_z = air["v_impact_z"]

    ground_motion = solve_ground_motion(
        exit_velocity_mph=ev,
        launch_angle_deg=launch,
        contact_height_ft=0.0,
        v_xy=v_impact_xy,
        v_z=v_impact_z,
    )
    d_ground = ground_motion["d_total"]
    fence_dist = fence_distance_for_spray(spray)
    d_total = min(fence_dist, d_landing + d_ground)
    t_ground_roll = ground_transit_time(ground_motion, d_ground)
    t_total = t_hang + t_ground_roll

    def position_at_t_air(t: float) -> Tuple[float, float]:
        if t <= t_hang:
            return _sample_air_at_time(air, t)
        if t >= t_total:
            return (d_total, 0.0)
        s_g, z_g = _sample_ground_at_time(ground_motion, 0.0, t - t_hang)
        return (min(d_total, d_landing + s_g), max(0.0, z_g))

    return {
        "exit_velocity_mph": round(ev, 1),
        "launch_angle_deg": round(launch, 1),
        "spray_angle_deg": round(spray, 1),
        "contact_height_ft": contact_h,
        "t_hang": round(t_hang, 3),
        "landing_distance_ft": round(d_landing, 1),
        "total_distance_ft": round(d_total, 1),
        "v_impact_xy": round(v_impact_xy, 1),
        "v_impact_z": round(v_impact_z, 1),
        "t_total": round(t_total, 3),
        "position_at_t": position_at_t_air,
    }


def solve_continuous_ball_flight(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    spray_angle_deg: float,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
) -> Dict[str, Any]:
    """
    Computes a continuous 4D ball trajectory connecting in-air flight
    to ground skip bounces and turf friction rollout.
    """
    ev = _clamp(float(exit_velocity_mph), 30.0, 125.0)
    launch = _clamp(float(launch_angle_deg), -30.0, 85.0)
    spray = _clamp(float(spray_angle_deg), -80.0, 80.0)
    contact_h = _clamp(float(contact_height_ft), 0.0, 6.0)

    if launch < GROUND_LAUNCH_ANGLE:
        ground_motion = solve_ground_motion(ev, launch, contact_h)
        t_hang = ground_motion["t_descent"]
        d_landing = ground_motion["d_descent"]
        d_total = min(MAX_GROUND_DISTANCE_FT, ground_motion["d_total"])
        t_total = ground_transit_time(ground_motion, d_total)
        v_impact_xy = ground_motion["v_roll0"]
        v_impact_z = ground_motion["hops"][0]["vz_rebound"] if ground_motion["hops"] else 0.0

        def position_at_t_ground(t: float) -> Tuple[float, float]:
            if t <= 0.0:
                return (0.0, contact_h)
            if t >= t_total:
                return (d_total, 0.0)
            s, z = _sample_ground_at_time(ground_motion, contact_h, t)
            return (min(s, d_total), max(0.0, z))

        return {
            "exit_velocity_mph": round(ev, 1),
            "launch_angle_deg": round(launch, 1),
            "spray_angle_deg": round(spray, 1),
            "contact_height_ft": contact_h,
            "t_hang": round(t_hang, 3),
            "landing_distance_ft": round(d_landing, 1),
            "total_distance_ft": round(d_total, 1),
            "v_impact_xy": round(v_impact_xy, 1),
            "v_impact_z": round(v_impact_z, 1),
            "t_total": round(t_total, 3),
            "position_at_t": position_at_t_ground,
        }

    return _build_air_to_ground_flight(ev, launch, spray, contact_h)


def generate_bounded_samples(
    ball_flight: Dict[str, Any],
    spray_deg: float,
    t_end: float,
    sample_count: int = 20,
) -> List[List[float]]:
    """
    Generates strictly monotonic 4D [x, y, z, t] trajectory samples bounded in [0, t_end].
    samples[0] is home plate release; samples[-1] is the exact intercept point.
    """
    phi = math.radians(spray_deg)
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    pos_fn = ball_flight["position_at_t"]
    t_end = max(0.01, float(t_end))
    contact_h = ball_flight.get("contact_height_ft", CONTACT_HEIGHT_FT)

    samples: List[List[float]] = []
    prev_s = 0.0
    for i in range(sample_count):
        u = i / (sample_count - 1)
        t = u * t_end
        if i == 0:
            samples.append([0.0, 0.0, round(contact_h, 2), 0.0])
            prev_s = 0.0
        elif i == sample_count - 1:
            s_end, z_end = pos_fn(t_end)
            s_end = max(prev_s, s_end)
            samples.append([
                round(s_end * sin_phi, 2),
                round(s_end * cos_phi, 2),
                round(z_end, 2),
                round(t_end, 3),
            ])
        else:
            s, z = pos_fn(t)
            s = max(prev_s, s)
            prev_s = s
            samples.append([
                round(s * sin_phi, 2),
                round(s * cos_phi, 2),
                round(z, 2),
                round(t, 3),
            ])

    return samples


def _clamp_unit(rating: float) -> float:
    """Normalizes a 0-100 rating to [0.0, 1.0]."""
    return _clamp(float(rating), 0.0, 100.0) / 100.0


def compute_pursuit_envelope(position_id: str, range_rating: float) -> float:
    """Returns position-scoped horizontal pursuit boundary (ft)."""
    pos = str(position_id or "").upper().strip()
    u_range = _clamp_unit(range_rating)
    if pos in ("LF", "CF", "RF"):
        return 120.0 + 25.0 * u_range
    if pos in ("1B", "2B", "3B", "SS"):
        return 60.0 + 25.0 * u_range
    return 35.0 + 15.0 * u_range


def effective_catch_margin(
    raw_margin: float,
    raw_distance_ft: float,
    is_infield: bool,
) -> float:
    """Applies long-pursuit fatigue/tracking decay past 85 ft for outfielders."""
    if not is_infield:
        return raw_margin - 0.015 * max(0.0, raw_distance_ft - 85.0)
    return raw_margin


def _attempt_catch(p_catch: float, rng: Optional[Any]) -> bool:
    """Resolves a catch probability roll via injected rng or deterministic >= 0.50 cutoff."""
    if rng is None:
        return p_catch >= 0.50
    return float(rng.random()) < p_catch


def _compute_airborne_pursuit_reach(
    f: FielderState,
    t: float,
    y: float,
    spray_deg: float,
    launch: float,
    d_total: float,
    s: float = 0.0,
    fence_dist: float = 400.0,
) -> Tuple[float, float, float]:
    """Computes a fielder's horizontal reach (ft), effective sprint speed (ft/s), and total delay (s)."""
    is_gap = (
        (launch <= 26.0 and 11.0 <= abs(spray_deg) <= 18.5)
        or (launch >= 18.0 and abs(spray_deg) >= 35.0)
        or (abs(spray_deg) >= 36.0)
    )
    is_blooper = 18.0 <= launch <= 25.0 and d_total <= 260.0
    if not f.is_infield and (is_gap or is_blooper):
        dt_read = (1.0 - f.baseball_iq / 100.0) * 0.35 + (1.0 - f.reaction_rating / 100.0) * 0.20
        route_mult = 0.85 + (f.baseball_iq / 100.0) * 0.15
    else:
        dt_read = 0.0
        route_mult = 1.0

    is_retreating = (not f.is_infield) and (y > f.y + 8.0)
    if is_retreating:
        dt_turn = 0.20 + (1.0 - f.route_rating / 100.0) * 0.15
        speed_mult = 0.90
    else:
        dt_turn = 0.0
        speed_mult = 1.0

    dt_track = (
        (1.0 - f.baseball_iq / 100.0) * 0.25
        if (not f.is_infield and s >= fence_dist - 15.0 and y > f.y)
        else 0.0
    )

    t_delay = f.reaction_delay_s + dt_read + dt_turn + dt_track
    eff_speed = f.sprint_speed_fps * f.route_efficiency * route_mult * speed_mult
    if t <= t_delay:
        return f.glove_radius_ft, eff_speed, t_delay

    dt_sprint = t - t_delay
    tau = 0.75 - (f.range_rating / 100.0) * 0.20
    d_sprint = eff_speed * (dt_sprint - tau * (1.0 - math.exp(-dt_sprint / tau)))
    r_max = compute_pursuit_envelope(f.position_id, f.range_rating)
    return min(r_max, d_sprint) + f.glove_radius_ft, eff_speed, t_delay


def _build_fielded_intercept(
    ball_flight: Dict[str, Any],
    spray_deg: float,
    winner: FielderState,
    fielding_type: str,
    s: float,
    t: float,
    x: float,
    y: float,
    z: float,
) -> InterceptResult:
    """Constructs a fielded InterceptResult with 20 bounded trajectory samples."""
    samples = generate_bounded_samples(ball_flight, spray_deg, t, 20)
    if fielding_type == "ROUTINE_FLY_CATCH" and samples:
        samples[-1][2] = round(z, 2)
    return InterceptResult(
        fielded=True,
        fielder_id=winner.position_id,
        fielder_name=winner.player.name,
        fielding_type=fielding_type,
        s_intercept=round(s, 1),
        t_intercept=round(t, 3),
        intercept_x=round(x, 2),
        intercept_y=round(y, 2),
        intercept_z=round(z, 2),
        fielder_start=(winner.x, winner.y),
        samples=samples,
        chase_speed_fps=round(winner.sprint_speed_fps, 2),
    )


def _evaluate_airborne_tick(
    defense: ActiveDefense,
    missed_fielders: set,
    t: float,
    s: float,
    z: float,
    x: float,
    y: float,
    is_descending: bool,
    is_routine_trajectory: bool,
    spray_deg: float,
    launch: float,
    d_total: float,
    fence_dist: float,
) -> Tuple[List[Tuple[float, FielderState, str, float, float]], List[Tuple[float, FielderState, str, float, float]]]:
    """
    Evaluates standing/reachable catch candidates and fallback dive/wall-leap candidates
    at airborne timestamp t, excluding locked-out fielders.
    """
    standing: List[Tuple[float, FielderState, str, float, float]] = []
    fallbacks: List[Tuple[float, FielderState, str, float, float]] = []
    at_wall = s >= fence_dist - 6.0

    for f in defense.fielders.values():
        if f.position_id in missed_fielders:
            continue
        if f.is_infield and y > 185.0:
            continue
        if not f.is_infield and y < 125.0:
            continue

        dist_from_start = f.distance_to(x, y)
        infield_leap = f.is_infield and dist_from_start <= (f.glove_radius_ft + 3.0)

        if at_wall:
            max_catch_z = min(10.5, f.max_vertical_reach_ft + 1.0)
        elif infield_leap:
            max_catch_z = f.max_vertical_reach_ft
        elif is_descending:
            max_catch_z = 5.5
        else:
            if dist_from_start > f.glove_radius_ft:
                continue
            max_catch_z = f.max_vertical_reach_ft

        if z > max_catch_z:
            continue

        r_reach, eff_speed, _ = _compute_airborne_pursuit_reach(
            f, t, y, spray_deg, launch, d_total, s=s, fence_dist=fence_dist
        )
        raw_margin = (r_reach - dist_from_start) / eff_speed if eff_speed > 0 else 0.0
        eff_margin = effective_catch_margin(raw_margin, dist_from_start, f.is_infield)

        if dist_from_start <= r_reach:
            if z >= 2.0 and not (at_wall and 6.5 <= z <= 10.5):
                if (
                    is_routine_trajectory
                    and eff_margin >= 0.25
                    and (f.is_infield or dist_from_start <= 85.0)
                ):
                    p_catch = 0.98 + 0.018 * (f.fielding_rating / 100.0)
                    standing.append((dist_from_start, f, "ROUTINE_FLY_CATCH", 5.0, p_catch))
                else:
                    long_tax = 0.011 * max(0.0, dist_from_start - 85.0) if not f.is_infield else 0.0
                    p_catch = _clamp(
                        0.55
                        + 0.25 * _clamp_unit(f.fielding_rating)
                        + 0.15 * _clamp_unit(f.route_rating)
                        + _clamp(0.35 * eff_margin, -0.45, 0.20)
                        - long_tax,
                        0.30,
                        0.98,
                    )
                    standing.append((dist_from_start, f, "RUNNING_CATCH", z, p_catch))
                continue
            elif z < 2.0 and eff_margin >= 0.0:
                p_catch = _clamp(0.45 + 0.45 * _clamp_unit(f.fielding_rating), 0.40, 0.92)
                standing.append((dist_from_start, f, "SLIDING_CATCH", max(0.0, z), p_catch))
                continue

        if at_wall and 6.5 <= z <= 10.5 and -0.25 <= eff_margin <= 0.10:
            p_catch = _clamp(
                0.25
                + 0.35 * _clamp_unit(f.fielding_rating)
                + 0.20 * _clamp_unit(f.range_rating),
                0.20,
                0.85,
            )
            fallbacks.append((dist_from_start, f, "WALL_LEAP", z, p_catch))
        elif z <= 2.5 and -0.22 <= eff_margin < 0.0 and f.can_slide():
            r_slide = (r_reach - f.glove_radius_ft) + f.reach_radius_ft
            if dist_from_start <= r_slide:
                p_catch = _clamp(0.20 + 0.40 * _clamp_unit(f.fielding_rating), 0.20, 0.65)
                fallbacks.append((dist_from_start, f, "SLIDING_CATCH", max(0.0, z), p_catch))

    standing.sort(key=lambda c: c[0])
    fallbacks.sort(key=lambda c: c[0])
    return standing, fallbacks


def solve_defense_intercept(
    ball_flight: Dict[str, Any],
    spray_deg: float,
    defense: ActiveDefense,
    rng: Optional[Any] = None,
) -> InterceptResult:
    """
    Simulates 3D fielder pursuit along the continuous ball flight path to solve
    the earliest valid defensive intercept and classify the fielding catch type.
    """
    phi = math.radians(spray_deg)
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    pos_fn = ball_flight["position_at_t"]
    t_total = float(ball_flight["t_total"])
    t_hang = float(ball_flight["t_hang"])
    d_landing = float(ball_flight["landing_distance_ft"])
    d_total = float(ball_flight["total_distance_ft"])
    fence_dist = fence_distance_for_spray(spray_deg)

    launch = ball_flight.get("launch_angle_deg", 15.0)
    is_ground_ball = launch < 10.0

    # 1. Infield Ground Ball Interception
    if is_ground_ball:
        ev = ball_flight.get("exit_velocity_mph", 90.0)
        candidates: List[Tuple[float, float, FielderState, float]] = []
        for f in defense.infielders():
            pos_id = f.position_id
            if pos_id not in ("P", "1B", "2B", "3B", "SS"):
                continue
            s_closest = f.x * sin_phi + f.y * cos_phi
            # Pitcher follow-through recovery
            if pos_id == "P" and s_closest < 50.0:
                continue
            if s_closest < 10.0 or s_closest > d_total + 5.0 or s_closest > 165.0:
                continue
            d_perp = abs(f.x * cos_phi - f.y * sin_phi)

            if pos_id == "P":
                if ev >= 82.0:
                    r_ground = 3.3 + (f.range_rating / 100.0) * 1.5
                else:
                    r_ground = 5.5 + (f.range_rating / 100.0) * 2.5
            elif pos_id in ("1B", "3B"):
                r_ground = f.reach_radius_ft + 5.0
            else:
                lo, hi = 0.0, t_total
                for _ in range(12):
                    mid = (lo + hi) / 2.0
                    if pos_fn(mid)[0] < s_closest:
                        lo = mid
                    else:
                        hi = mid
                t_transit = lo
                dt_sprint = max(0.0, t_transit - f.reaction_delay_s)
                tau = 0.65 - (f.range_rating / 100.0) * 0.15
                d_sprint = (
                    f.sprint_speed_fps * (dt_sprint - tau * (1.0 - math.exp(-dt_sprint / tau)))
                    if dt_sprint > 0.0
                    else 0.0
                )
                r_dynamic = d_sprint * f.route_efficiency + f.reach_radius_ft
                r_max_infield = 24.0 + (f.range_rating / 100.0) * 5.0
                r_ground = min(r_max_infield, r_dynamic)

            if d_perp <= r_ground:
                dist = f.distance_to(s_closest * sin_phi, s_closest * cos_phi)
                candidates.append((s_closest, dist, f, d_perp))

        if candidates:
            candidates.sort(key=lambda c: (c[0], c[1]))
            s_field, _, winner, d_perp = candidates[0]
            lo, hi = 0.0, t_total
            for _ in range(15):
                mid = (lo + hi) / 2.0
                s_mid, _ = pos_fn(mid)
                if s_mid < s_field:
                    lo = mid
                else:
                    hi = mid
            t_field = lo
            x_field = s_field * sin_phi
            y_field = s_field * cos_phi
            is_backhand = (
                (winner.position_id in ("SS", "3B") and spray_deg > 0)
                or (winner.position_id in ("2B", "1B") and spray_deg < 0)
            )
            fielding_type = "BACKHAND_PICK" if (d_perp > winner.glove_radius_ft and is_backhand) else "GROUND_SCOOP"
            return _build_fielded_intercept(
                ball_flight, spray_deg, winner, fielding_type, s_field, t_field, x_field, y_field, 0.0
            )

    # 2. Airborne Flight Interception (t <= t_hang)
    dt = 0.02
    steps = int(math.ceil(t_hang / dt))
    missed_fielders: set = set()
    if not is_ground_ball:
        t_apex = 0.0
        z_peak = 0.0
        apex_steps = 40
        for i in range(apex_steps + 1):
            t_probe = min(t_hang, i * (t_hang / max(1, apex_steps)))
            _, z_probe = pos_fn(t_probe)
            if z_probe > z_peak:
                z_peak = z_probe
                t_apex = t_probe

        is_routine_trajectory = launch >= 22.0 or t_hang >= 3.8

        # Pass 1: evaluate standing/reachable catches across ticks before falling back to dive/wall-leap
        for pass_mode in ("standing", "fallback"):
            for step in range(steps + 1):
                t = min(t_hang, step * dt)
                s, z = pos_fn(t)
                if s >= fence_dist:
                    break

                is_descending = t >= t_apex
                x = s * sin_phi
                y = s * cos_phi
                standing_cands, fallback_cands = _evaluate_airborne_tick(
                    defense=defense,
                    missed_fielders=missed_fielders,
                    t=t,
                    s=s,
                    z=z,
                    x=x,
                    y=y,
                    is_descending=is_descending,
                    is_routine_trajectory=is_routine_trajectory,
                    spray_deg=spray_deg,
                    launch=launch,
                    d_total=d_total,
                    fence_dist=fence_dist,
                )
                active_cands = standing_cands if pass_mode == "standing" else fallback_cands
                for _, winner, fielding_type, intercept_z, p_catch in active_cands:
                    if winner.position_id in missed_fielders:
                        continue
                    if _attempt_catch(p_catch, rng):
                        return _build_fielded_intercept(
                            ball_flight, spray_deg, winner, fielding_type, s, t, x, y, intercept_z
                        )
                    missed_fielders.add(winner.position_id)

    # 3. Ball Lands Uncaught: Outfielders Retrieve Rolling Ball
    steps_total = int(math.ceil(t_total / dt))
    min_recovery_t = (t_hang + 0.35) if missed_fielders else t_hang
    for step in range(steps + 1, steps_total + 1):
        t = min(t_total, step * dt)
        if missed_fielders and t < min_recovery_t:
            continue
        s, z = pos_fn(t)
        if s >= fence_dist:
            break
        if z > 5.5:
            continue
        x = s * sin_phi
        y = s * cos_phi
        candidates_out: List[Tuple[float, FielderState]] = []
        for f in defense.outfielders():
            dist = f.distance_to(x, y)
            if is_ground_ball:
                dt_sprint = max(0.0, t - f.reaction_delay_s)
                tau = 0.65 - (f.range_rating / 100.0) * 0.15
                d_sprint = (
                    f.sprint_speed_fps * (dt_sprint - tau * (1.0 - math.exp(-dt_sprint / tau)))
                    if dt_sprint > 0.0
                    else 0.0
                )
                r_reach = d_sprint * f.route_efficiency + f.glove_radius_ft
            else:
                y_landing = d_landing * cos_phi
                r_at_hang, _, _ = _compute_airborne_pursuit_reach(
                    f, t_hang, y_landing, spray_deg, launch, d_total, s=d_landing, fence_dist=fence_dist
                )
                chase_speed = f.sprint_speed_fps * f.route_efficiency
                t_resume = (t_hang + 0.35) if f.position_id in missed_fielders else t_hang
                r_reach = r_at_hang + chase_speed * max(0.0, t - t_resume)
            if dist <= r_reach:
                candidates_out.append((dist, f))
        if candidates_out:
            candidates_out.sort(key=lambda c: c[0])
            _, winner = candidates_out[0]
            return _build_fielded_intercept(
                ball_flight, spray_deg, winner, "GROUND_SCOOP", s, t, x, y, z
            )

    # 4. Ball reached rest or wall unfielded
    s_end = min(d_total, fence_dist)
    end_x = round(s_end * sin_phi, 2)
    end_y = round(s_end * cos_phi, 2)
    chaser = defense.nearest_fielder_to(end_x, end_y, outfield_only=True, by_eta=True)
    samples = generate_bounded_samples(ball_flight, spray_deg, t_total, 20)
    return InterceptResult(
        fielded=False,
        fielder_id=chaser.position_id,
        fielder_name=chaser.player.name,
        fielding_type="UNFIELDED",
        s_intercept=round(s_end, 1),
        t_intercept=round(t_total, 3),
        intercept_x=end_x,
        intercept_y=end_y,
        intercept_z=0.0,
        fielder_start=(chaser.x, chaser.y),
        samples=samples,
        chase_speed_fps=round(chaser.sprint_speed_fps, 2),
    )
