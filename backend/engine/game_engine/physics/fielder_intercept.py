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
from backend.engine.game_engine.fielding_logic.zones import is_in_responsibility_zone
from backend.engine.game_engine.physics.ball_flight import (
    CONTACT_HEIGHT_FT,
    EVENT_TOUCHDOWN,
    BattedBallTrajectory,
    TrajectoryEvent,
    _clamp,
    append_deflection,
    build_flight_motion_dict,
    fence_distance_for_spray,
)


TAU_ACCEL_S = 0.60
INFIELD_RECOVERY_MAX_DIST_FT = 145.0
INFIELD_RECOVERY_MAX_SPEED_FPS = 45.0
PITCHER_RECOVERY_MAX_DIST_FT = 72.0


def compute_directional_modifiers(
    fielder_xy: Tuple[float, float],
    target_xy: Tuple[float, float],
) -> Tuple[float, float, float]:
    """
    Statcast directional cone modifier relative to Home Plate (0, 0).
    Returns (speed_mult, turn_delay_s, angle_deg).
    0 deg = straight in toward home, 90 deg = lateral, 180 deg = straight back toward wall.
    """
    fx, fy = fielder_xy
    tx, ty = target_xy

    to_home_x, to_home_y = -fx, -fy
    home_dist = math.hypot(to_home_x, to_home_y)

    run_x, run_y = tx - fx, ty - fy
    run_dist = math.hypot(run_x, run_y)

    if home_dist < 1e-3 or run_dist < 1e-3:
        return 1.0, 0.0, 0.0

    cos_alpha = max(
        -1.0,
        min(1.0, (to_home_x * run_x + to_home_y * run_y) / (home_dist * run_dist)),
    )
    angle_deg = math.degrees(math.acos(cos_alpha))

    if angle_deg >= 150.0:
        return 0.86, 0.08, angle_deg
    if angle_deg > 60.0:
        return 0.97, 0.03, angle_deg
    return 1.00, 0.00, angle_deg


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
    reaction_delay_s: Optional[float] = None
    direction_angle_deg: Optional[float] = None
    events: Tuple[TrajectoryEvent, ...] = ()


def solve_continuous_ball_flight(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    spray_angle_deg: float,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    backspin_rpm: Optional[float] = None,
    sidespin_rpm: Optional[float] = None,
    trajectory: Optional[BattedBallTrajectory] = None,
    wall_enabled: bool = True,
) -> Dict[str, Any]:
    """
    Computes a continuous 3D ball trajectory connecting in-air flight
    to ground skip bounces, curved wall interactions, and turf friction rollout.
    """
    return build_flight_motion_dict(
        exit_velocity_mph=exit_velocity_mph,
        launch_angle_deg=launch_angle_deg,
        spray_angle_deg=spray_angle_deg,
        contact_height_ft=contact_height_ft,
        backspin_rpm=backspin_rpm,
        sidespin_rpm=sidespin_rpm,
        trajectory=trajectory,
        wall_enabled=wall_enabled,
    )


def generate_bounded_samples(
    ball_flight: Dict[str, Any],
    spray_deg: float,
    t_end: float,
    sample_count: Optional[int] = None,
) -> List[List[float]]:
    """
    Generates event-pinned 4D [x, y, z, t] trajectory samples bounded in [0, t_end].
    Allows non-monotonic radial distances on wall caroms while keeping timestamps monotonic.
    """
    traj = ball_flight.get("trajectory")
    t_end_val = max(0.01, float(t_end))
    if isinstance(traj, BattedBallTrajectory):
        if sample_count is None:
            return traj.samples_until(t_end_val)
        sc = max(2, min(64, int(sample_count)))
        return traj.samples_until(t_end_val, min_samples=sc, max_samples=sc)

    phi = math.radians(spray_deg)
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    pos_3d_fn = ball_flight.get("position_3d_at_t")
    pos_fn = ball_flight["position_at_t"]
    sc = 20 if sample_count is None else max(2, min(64, int(sample_count)))
    contact_h = ball_flight.get("contact_height_ft", CONTACT_HEIGHT_FT)

    samples: List[List[float]] = []
    for i in range(sc):
        t = (i / (sc - 1)) * t_end_val
        if i == 0:
            samples.append([0.0, 0.0, round(contact_h, 2), 0.0])
        elif pos_3d_fn is not None:
            px, py, pz = pos_3d_fn(t)
            samples.append([round(px, 2), round(py, 2), round(pz, 2), round(t, 3)])
        else:
            s, z = pos_fn(t)
            samples.append([round(s * sin_phi, 2), round(s * cos_phi, 2), round(z, 2), round(t, 3)])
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
    return 52.0 + 15.0 * u_range


def effective_catch_margin(
    raw_margin: float,
    raw_distance_ft: float,
    is_infield: bool,
) -> float:
    """Applies long-pursuit fatigue/tracking decay past 85 ft for outfielders."""
    if not is_infield:
        return raw_margin - 0.015 * max(0.0, raw_distance_ft - 85.0)
    return raw_margin


def _attempt_catch_with_margin(p_catch: float, rng: Optional[Any]) -> Tuple[bool, float]:
    """Resolves a catch probability roll and returns (caught, p_catch - roll) with <= 1 RNG call."""
    roll = 0.50 if rng is None else float(rng.random())
    return roll < p_catch, p_catch - roll


def _attempt_catch(p_catch: float, rng: Optional[Any]) -> bool:
    """Resolves a catch probability roll via injected rng or deterministic >= 0.50 cutoff."""
    caught, _ = _attempt_catch_with_margin(p_catch, rng)
    return caught


def _compute_airborne_pursuit_reach(
    f: FielderState,
    t: float,
    y: float,
    spray_deg: float,
    launch: float,
    d_total: float,
    s: float = 0.0,
    fence_dist: float = 400.0,
    x: Optional[float] = None,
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

    target_x = f.x if x is None else x
    speed_mult, turn_delay_s, angle_deg = compute_directional_modifiers((f.x, f.y), (target_x, y))

    if (not f.is_infield) and (y > f.y + 8.0):
        turn_delay_s = max(0.08, 0.20 + (1.0 - f.route_rating / 100.0) * 0.15)
        speed_mult = 0.86 if angle_deg >= 150.0 else 0.90
    else:
        speed_mult = 1.0
        turn_delay_s = 0.0

    dt_track = (
        (1.0 - f.baseball_iq / 100.0) * 0.25
        if (not f.is_infield and s >= fence_dist - 15.0 and y > f.y)
        else 0.0
    )

    t_delay = f.reaction_delay_s + dt_read + turn_delay_s + dt_track
    eff_speed = f.sprint_speed_fps * f.route_efficiency * route_mult * speed_mult
    if t <= t_delay:
        reflex_radius = min(1.5, f.glove_radius_ft)
        u_react = max(0.0, min(1.0, t / t_delay)) if t_delay > 0.0 else 1.0
        pre_reach = reflex_radius + (f.glove_radius_ft - reflex_radius) * u_react
        return pre_reach, eff_speed, t_delay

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
    chase_speed_fps: Optional[float] = None,
    reaction_delay_s: Optional[float] = None,
    direction_angle_deg: Optional[float] = None,
    trajectory_override: Optional[BattedBallTrajectory] = None,
) -> InterceptResult:
    """Constructs a fielded InterceptResult with event-pinned trajectory samples."""
    active_traj = trajectory_override if trajectory_override is not None else ball_flight.get("trajectory")
    if isinstance(active_traj, BattedBallTrajectory):
        samples = active_traj.samples_until(max(0.01, float(t)))
        events = tuple(e for e in active_traj.events if e.t_s <= t + 1e-6)
    else:
        samples = generate_bounded_samples(ball_flight, spray_deg, t)
        events = ()
    if fielding_type == "ROUTINE_FLY_CATCH" and samples:
        samples[-1][2] = round(z, 2)
    speed_mult, turn_delay_s, angle_deg = compute_directional_modifiers((winner.x, winner.y), (x, y))
    eff_speed = (
        chase_speed_fps
        if chase_speed_fps is not None
        else winner.sprint_speed_fps * winner.route_efficiency * speed_mult
    )
    eff_reaction = (
        reaction_delay_s
        if reaction_delay_s is not None
        else winner.reaction_delay_s + turn_delay_s
    )
    eff_angle = direction_angle_deg if direction_angle_deg is not None else angle_deg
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
        chase_speed_fps=round(eff_speed, 3),
        reaction_delay_s=round(eff_reaction, 4),
        direction_angle_deg=round(eff_angle, 2),
        events=events,
    )


def _synthesized_catcher() -> FielderState:
    """Synthesizes Catcher (C) behind home plate for foul/home-plate pop-up pursuit."""
    from backend.engine.models.player import Player

    catcher = Player(
        name="Catcher",
        position="C",
        ratings={"speed": 45.0, "fielding": 75.0, "range": 60.0, "reaction": 75.0},
    )
    return FielderState(player=catcher, position_id="C", x=0.0, y=-2.5, depth_ft=2.5)


def _priority_rank(
    f: FielderState,
    x: float,
    y: float,
    z: float,
    s: float,
    *,
    is_ground_ball: bool,
    margin_ft: float,
) -> Tuple[int, int, float]:
    """Ranks candidate interceptors by (zone_tier, hierarchy_rank, distance_ft).

    Priority governs ONLY call-off ordering; it never alters reach or catch probability.
    """
    pos = str(f.position_id or "").upper().strip()
    if is_in_responsibility_zone(pos, x, y, margin_ft=0.0):
        tier = 0
    elif is_in_responsibility_zone(pos, x, y, margin_ft=margin_ft):
        tier = 1
    else:
        tier = 2

    if not is_ground_ball:
        if pos == "CF":
            hierarchy_rank = 0
        elif pos in ("LF", "RF"):
            hierarchy_rank = 1
        elif pos in ("1B", "2B", "3B", "SS"):
            hierarchy_rank = 2
        elif pos == "P":
            hierarchy_rank = 3
        elif pos == "C":
            hierarchy_rank = 4 if y > 15.0 else 2
        else:
            hierarchy_rank = 4
    elif s <= 165.0:
        if pos in ("1B", "2B", "3B", "SS"):
            hierarchy_rank = 0
        elif pos == "P":
            hierarchy_rank = 1
        elif pos == "C":
            hierarchy_rank = 2
        elif pos in ("LF", "CF", "RF"):
            hierarchy_rank = 3
        else:
            hierarchy_rank = 4
    else:
        if pos == "CF":
            hierarchy_rank = 0
        elif pos in ("LF", "RF"):
            hierarchy_rank = 1
        else:
            hierarchy_rank = 2

    return (tier, hierarchy_rank, f.distance_to(x, y))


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

    fielders_to_check = list(defense.fielders.values())
    if "C" not in defense.fielders:
        catcher_state = getattr(defense, "catcher", None)
        fielders_to_check.append(
            catcher_state if catcher_state is not None else _synthesized_catcher()
        )

    for f in fielders_to_check:
        if f.position_id in missed_fielders:
            continue

        if not is_descending and t < f.reaction_delay_s:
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
            if dist_from_start > f.glove_radius_ft or t < f.reaction_delay_s:
                continue
            max_catch_z = f.max_vertical_reach_ft

        if z > max_catch_z:
            continue

        r_reach, eff_speed, t_delay = _compute_airborne_pursuit_reach(
            f, t, y, spray_deg, launch, d_total, s=s, fence_dist=fence_dist, x=x
        )
        raw_margin = (r_reach - dist_from_start) / eff_speed if eff_speed > 0 else 0.0
        eff_margin = effective_catch_margin(raw_margin, dist_from_start, f.is_infield)
        react_scale = max(0.25, min(1.0, t / t_delay)) if (t < t_delay and t_delay > 0.0) else 1.0

        if dist_from_start <= r_reach:
            if z >= 2.0 and not (at_wall and 6.5 <= z <= 10.5):
                if (
                    t >= t_delay
                    and is_routine_trajectory
                    and eff_margin >= 0.25
                    and (f.is_infield or dist_from_start <= 85.0)
                ):
                    p_catch = 0.98 + 0.018 * _clamp_unit(f.fielding_rating)
                    standing.append((dist_from_start, f, "ROUTINE_FLY_CATCH", 5.0, p_catch))
                else:
                    long_tax = 0.011 * max(0.0, dist_from_start - 85.0) if not f.is_infield else 0.0
                    p_catch = _clamp(
                        (
                            0.55
                            + 0.25 * _clamp_unit(f.fielding_rating)
                            + 0.15 * _clamp_unit(f.route_rating)
                            + _clamp(0.35 * eff_margin, -0.45, 0.20)
                            - long_tax
                        )
                        * react_scale,
                        0.20,
                        0.98,
                    )
                    standing.append((dist_from_start, f, "RUNNING_CATCH", z, p_catch))
                continue
            elif z < 2.0 and eff_margin >= 0.0:
                p_catch = _clamp(0.45 + 0.45 * _clamp_unit(f.fielding_rating), 0.40, 0.92)
                standing.append((dist_from_start, f, "SLIDING_CATCH", max(0.0, z), p_catch))
                continue

        if at_wall and 6.5 <= z <= 10.5 and eff_margin >= -0.25:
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

    standing.sort(
        key=lambda c: _priority_rank(c[1], x, y, c[3], s, is_ground_ball=False, margin_ft=15.0)
    )
    fallbacks.sort(
        key=lambda c: _priority_rank(c[1], x, y, c[3], s, is_ground_ball=False, margin_ft=15.0)
    )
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
    pos_3d_fn = ball_flight.get("position_3d_at_t")
    traj = ball_flight.get("trajectory")
    hr_evt = ball_flight.get("hr_event")
    wall_evt = ball_flight.get("wall_hit_event")
    t_total = float(ball_flight["t_total"])
    t_hang = float(ball_flight["t_hang"])
    d_landing = float(ball_flight["landing_distance_ft"])
    d_total = float(ball_flight["total_distance_ft"])
    fence_dist = 60.0 if abs(spray_deg) > 90.0 else fence_distance_for_spray(spray_deg)

    def _xyz_at(t_query: float) -> Tuple[float, float, float, float]:
        if pos_3d_fn is not None:
            px, py, pz = pos_3d_fn(t_query)
            return px, py, pz, math.hypot(px, py)
        ps, pz = pos_fn(t_query)
        return ps * sin_phi, ps * cos_phi, pz, ps

    launch = ball_flight.get("launch_angle_deg", 15.0)
    is_ground_ball = launch < 10.0

    # 1. Infield Ground Ball Interception (chronological angled pursuit)
    dt = 0.02
    if is_ground_ball:
        ev = ball_flight.get("exit_velocity_mph", 90.0)
        steps_infield = int(math.ceil(t_total / dt))
        for step in range(steps_infield + 1):
            t = min(t_total, step * dt)
            x, y, z, s = _xyz_at(t)
            if wall_evt is None and (s > 165.0 or s > d_total + 5.0):
                break
            if s < 10.0 or z > 4.5:
                continue
            cands: List[Tuple[float, FielderState]] = []
            for f in defense.infielders():
                pos_id = f.position_id
                if pos_id not in ("P", "1B", "2B", "3B", "SS"):
                    continue
                if pos_id == "P" and (s < 50.0 or ev >= 85.0):
                    continue
                s_closest = f.x * sin_phi + f.y * cos_phi
                if pos_id != "P" and ev >= 75.0:
                    d_perp = abs(f.x * cos_phi - f.y * sin_phi)
                    lateral_u = _clamp((d_perp - f.glove_radius_ft) / 15.0, 0.0, 1.0)
                    ev_u = _clamp((ev - 75.0) / 30.0, 0.0, 1.0)
                    skill_u = _clamp_unit(
                        0.5 * f.fielding_rating + 0.3 * f.reaction_rating + 0.2 * f.baseball_iq
                    )
                    min_s_offset = (-2.0 + 5.0 * ev_u + (0.65 - skill_u) * 8.0) * lateral_u
                    if s < s_closest + min_s_offset:
                        continue
                dist = f.distance_to(x, y)
                if pos_id == "P":
                    r_p = (3.2 + (f.range_rating / 100.0) * 1.4) if ev >= 82.0 else (5.0 + (f.range_rating / 100.0) * 2.0)
                    r_ground = r_p if t >= f.reaction_delay_s * 0.5 else min(1.5, r_p)
                else:
                    if t <= f.reaction_delay_s:
                        u_react = max(0.0, min(1.0, t / f.reaction_delay_s)) if f.reaction_delay_s > 0.0 else 1.0
                        reflex = min(1.8, f.glove_radius_ft)
                        r_ground = reflex + (f.glove_radius_ft - reflex) * u_react
                    else:
                        dt_sprint = t - f.reaction_delay_s
                        tau = 0.65 - (f.range_rating / 100.0) * 0.15
                        d_sprint = f.sprint_speed_fps * (dt_sprint - tau * (1.0 - math.exp(-dt_sprint / tau)))
                        r_dynamic = d_sprint * f.route_efficiency + f.reach_radius_ft
                        r_cap = (
                            15.5 + (f.range_rating / 100.0) * 4.5
                            if pos_id in ("1B", "3B")
                            else 18.0 + (f.range_rating / 100.0) * 6.0
                        )
                        r_ground = min(r_cap, r_dynamic)
                if dist <= r_ground:
                    cands.append((dist, f))

            if cands:
                cands.sort(
                    key=lambda c: _priority_rank(
                        c[1], x, y, 0.0, s, is_ground_ball=True, margin_ft=8.0
                    )
                )
                d_intercept, winner = cands[0]
                is_backhand = (
                    (winner.position_id in ("SS", "3B") and spray_deg > 0)
                    or (winner.position_id in ("2B", "1B") and spray_deg < 0)
                )
                fielding_type = "BACKHAND_PICK" if (d_intercept > winner.glove_radius_ft and is_backhand) else "GROUND_SCOOP"
                return _build_fielded_intercept(
                    ball_flight, spray_deg, winner, fielding_type, s, t, x, y, 0.0
                )

    # 2. Airborne Flight Interception (t <= t_hang)
    dt = 0.02
    steps = int(math.ceil(t_hang / dt))
    missed_fielders: set = set()
    deflect_t: Optional[float] = None
    if not is_ground_ball:
        t_apex = 0.0
        z_peak = 0.0
        apex_steps = 40
        for i in range(apex_steps + 1):
            t_probe = min(t_hang, i * (t_hang / max(1, apex_steps)))
            _, _, z_probe, _ = _xyz_at(t_probe)
            if z_probe > z_peak:
                z_peak = z_probe
                t_apex = t_probe

        is_routine_trajectory = launch >= 22.0 or t_hang >= 3.8

        # Single chronological pass: at each tick, check standing catches then fallback dives/wall-leaps
        # so the earliest valid intercept locks fielding_type without a later tick overriding it.
        for step in range(steps + 1):
            t = min(t_hang, step * dt)
            if hr_evt is not None and t >= hr_evt.t_s:
                break
            x, y, z, s = _xyz_at(t)
            phi_t = math.degrees(math.atan2(x, y)) if s > 1e-6 else spray_deg
            fence_dist_t = 60.0 if abs(phi_t) > 90.0 else fence_distance_for_spray(phi_t)
            if wall_evt is None and s >= fence_dist_t:
                break

            is_descending = t >= t_apex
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
                spray_deg=phi_t,
                launch=launch,
                d_total=d_total,
                fence_dist=fence_dist_t,
            )
            for active_cands in (standing_cands, fallback_cands):
                for _, winner, fielding_type, intercept_z, p_catch in active_cands:
                    if winner.position_id in missed_fielders:
                        continue
                    caught, catch_margin = _attempt_catch_with_margin(p_catch, rng)
                    if caught:
                        return _build_fielded_intercept(
                            ball_flight, spray_deg, winner, fielding_type, s, t, x, y, intercept_z
                        )
                    missed_fielders.add(winner.position_id)
                    if isinstance(traj, BattedBallTrajectory) and deflect_t is None:
                        vx_in, vy_in, vz_in = traj.velocity_at_t(t)
                        deflect_scale = 0.25 + 0.15 * max(0.0, 1.0 + max(-1.0, catch_margin))
                        dx_off = x - winner.x
                        dy_off = y - winner.y
                        off_len = math.hypot(dx_off, dy_off)
                        kick_x = (dx_off / off_len) * 8.0 if off_len > 1e-4 else 0.0
                        kick_y = (dy_off / off_len) * 8.0 if off_len > 1e-4 else 0.0
                        vz_def = max(7.0, abs(vz_in) * 0.28)
                        traj = append_deflection(
                            traj,
                            t,
                            (vx_in * deflect_scale + kick_x, vy_in * deflect_scale + kick_y, vz_def),
                            (traj.backspin_rpm * 0.25, traj.sidespin_rpm * 0.25),
                        )
                        pos_3d_fn = traj.position_at_t
                        t_total = traj.states[-1].t_s
                        t_hang = max(t_hang, next((e.t_s for e in traj.events if e.t_s >= t and e.event_type == EVENT_TOUCHDOWN), t_total))
                        deflect_t = t
                        break
                if deflect_t is not None:
                    break
            if deflect_t is not None:
                break

    # 3. Ball Lands / Caroms / Deflects Uncaught: Outfielders Retrieve Ball
    steps_total = int(math.ceil(t_total / dt))
    phase3_start_t = max(t_hang, deflect_t if deflect_t is not None else 0.0)
    phase3_start_step = int(math.floor(phase3_start_t / dt))
    min_recovery_t = (max(t_hang, (deflect_t or 0.0)) + 0.35) if missed_fielders else (t_hang + 0.06)
    for step in range(phase3_start_step + 1, steps_total + 1):
        t = min(t_total, step * dt)
        if t < min_recovery_t:
            continue
        if hr_evt is not None and t >= hr_evt.t_s:
            break
        x, y, z, s = _xyz_at(t)
        if z > 5.5:
            continue
        candidates_out: List[Tuple[float, FielderState, bool]] = []
        eligible_out = list(defense.outfielders())
        ball_speed_xy = 0.0
        if isinstance(traj, BattedBallTrajectory):
            vx_t, vy_t, _ = traj.velocity_at_t(t)
            ball_speed_xy = math.hypot(vx_t, vy_t)
        if s <= INFIELD_RECOVERY_MAX_DIST_FT and (
            not is_ground_ball or ball_speed_xy <= INFIELD_RECOVERY_MAX_SPEED_FPS
        ):
            eligible_infield = [
                f for f in defense.infielders()
                if f.position_id in ("1B", "2B", "3B", "SS")
                or (f.position_id == "P" and s <= PITCHER_RECOVERY_MAX_DIST_FT)
            ]
            eligible_fielders = eligible_infield + eligible_out
        else:
            eligible_fielders = eligible_out
        for f in eligible_fielders:
            dist = f.distance_to(x, y)
            if is_ground_ball or f.is_infield:
                dt_sprint = max(0.0, t - f.reaction_delay_s)
                tau = 0.65 - (f.range_rating / 100.0) * 0.15
                d_sprint = (
                    f.sprint_speed_fps * (dt_sprint - tau * (1.0 - math.exp(-dt_sprint / tau)))
                    if dt_sprint > 0.0
                    else 0.0
                )
                r_reach = d_sprint * f.route_efficiency + f.glove_radius_ft
                if f.is_infield:
                    r_reach = min(compute_pursuit_envelope(f.position_id, f.range_rating), r_reach)
            else:
                y_landing = d_landing * cos_phi
                r_at_hang, _, _ = _compute_airborne_pursuit_reach(
                    f, t_hang, y_landing, spray_deg, launch, d_total, s=d_landing, fence_dist=fence_dist
                )
                chase_speed = f.sprint_speed_fps * f.route_efficiency
                t_resume = (max(t_hang, deflect_t or 0.0) + 0.35) if f.position_id in missed_fielders else t_hang
                r_reach = r_at_hang + chase_speed * max(0.0, t - t_resume)
            if dist <= r_reach:
                candidates_out.append((dist, f, f.is_infield))
        if candidates_out:
            candidates_out.sort(
                key=lambda c: _priority_rank(
                    c[1], x, y, z, s, is_ground_ball=True, margin_ft=25.0
                )
            )
            _, winner, _ = candidates_out[0]
            return _build_fielded_intercept(
                ball_flight,
                spray_deg,
                winner,
                "GROUND_SCOOP",
                s,
                t,
                x,
                y,
                z,
                trajectory_override=traj if isinstance(traj, BattedBallTrajectory) else None,
            )

    # 4. Ball reached rest or wall unfielded
    end_x, end_y, end_z, s_end = _xyz_at(t_total)
    end_x = round(end_x, 2)
    end_y = round(end_y, 2)
    chaser = defense.nearest_fielder_to(end_x, end_y, outfield_only=True, by_eta=True)
    if isinstance(traj, BattedBallTrajectory):
        samples = traj.samples_until(max(0.01, float(t_total)))
        events = tuple(e for e in traj.events if e.t_s <= t_total + 1e-6)
    else:
        samples = generate_bounded_samples(ball_flight, spray_deg, t_total)
        events = ()
    return InterceptResult(
        fielded=False,
        fielder_id=chaser.position_id,
        fielder_name=chaser.player.name,
        fielding_type="UNFIELDED",
        s_intercept=round(s_end, 1),
        t_intercept=round(t_total, 3),
        intercept_x=end_x,
        intercept_y=end_y,
        intercept_z=round(max(0.0, end_z), 2),
        fielder_start=(chaser.x, chaser.y),
        samples=samples,
        chase_speed_fps=round(chaser.sprint_speed_fps, 2),
        events=events,
    )
