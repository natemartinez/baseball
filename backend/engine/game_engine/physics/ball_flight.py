from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
import math
import os
from typing import Any, Dict, List, Optional, Tuple

G = 32.174
MPH_TO_FPS = 1.46667
CONTACT_HEIGHT_FT = 3.0
TRACE_SAMPLE_COUNT = 20
MODEL_VERSION = '3d-collision-v1'

DRAG_K_AT_45 = 0.20
DRAG_K_AT_70 = 0.12
GROUND_LAUNCH_ANGLE = 10.0

# Dr. Alan Nathan 3D aerodynamic & collision constants (imperial: ft, s, rpm)
NATHAN_K0 = 0.0053  # rho * A / (2 * m) in ft^-1 at sea level (~70 F)
CD_BASE = 0.346
CD_SPIN_COEFF = 0.30
CL_SLOPE = 0.59
CL_MAX = 0.26
SPIN_DECAY_PER_S = 0.045
AIR_STEP_DT = 0.02
MAX_FLIGHT_TIME_S = 10.0
MAX_AIR_BOUNCES = 5
MAX_WALL_IMPACTS = 3
WALL_COR_NORMAL = 0.45
WALL_TANGENT_DAMP = 0.86
WALL_VERT_DAMP = 0.72
INFIELD_DIRT_RADIUS_FT = 135.0
INFIELD_GRASS_INNER_RADIUS_FT = 50.0
RPM_TO_RAD_S = (2.0 * math.pi) / 60.0

# Dr. Alan Nathan's gold-standard baseball trajectory model
AIR_DRAG_GROUND_FACTOR = 0.93
COR_VERTICAL_DIRT = 0.52
COR_HORIZONTAL_DIRT = 0.78
COR_VERTICAL_GRASS = 0.42
COR_HORIZONTAL_GRASS = 0.70
COR_VERTICAL = 0.52
COR_HORIZONTAL = 0.82
SKID_TO_ROLL_FACTOR = 0.88
TURF_FRICTION_COEFF = 0.48
HOP_CUTOFF_APEX_FT = 0.20
MAX_GROUND_DISTANCE_FT = 420.0

PARK_FENCE_CENTER_FT = 420.0
PARK_FENCE_LINE_FT = 350.0
FOUL_LINE_DEG = 45.0
WALL_SWEEP_MIN_DEG = -48.0
WALL_SWEEP_MAX_DEG = 48.0
WALL_HEIGHT_FT = 8.0
WALL_RAIL_HEIGHT_FT = 0.5
WALL_TOTAL_HEIGHT_FT = WALL_HEIGHT_FT + WALL_RAIL_HEIGHT_FT
WARNING_TRACK_WIDTH_FT = 15.0
BALL_RADIUS_FT = 0.121

MIN_TRACE_SAMPLES = 16
MAX_TRACE_SAMPLES = 48
TRACE_JSON_BUDGET_BYTES = 4096

EVENT_TOUCHDOWN = 'TOUCHDOWN'
EVENT_BOUNCE = 'BOUNCE'
EVENT_WALL_HIT = 'WALL_HIT'
EVENT_OVER_WALL_HR = 'OVER_WALL_HR'
EVENT_DEFLECT = 'DEFLECT'
EVENT_REST = 'REST'
TRAJECTORY_EVENT_TYPES = frozenset({
    EVENT_TOUCHDOWN,
    EVENT_BOUNCE,
    EVENT_WALL_HIT,
    EVENT_OVER_WALL_HR,
    EVENT_DEFLECT,
    EVENT_REST,
})


def _require_finite_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f'{field_name} must be a real number, got {type(value).__name__}')
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f'{field_name} must be finite, got {value!r}')
    return number


def _require_vec3(vec: Tuple[Any, Any, Any], field_name: str) -> Tuple[float, float, float]:
    if not isinstance(vec, tuple) or len(vec) != 3:
        raise TypeError(f'{field_name} must be a 3-tuple')
    return (
        _require_finite_float(vec[0], f'{field_name}[0]'),
        _require_finite_float(vec[1], f'{field_name}[1]'),
        _require_finite_float(vec[2], f'{field_name}[2]'),
    )


def fence_distance_for_spray(spray_angle_deg: float) -> float:
    fraction = min(abs(spray_angle_deg), FOUL_LINE_DEG) / FOUL_LINE_DEG
    return PARK_FENCE_CENTER_FT - (PARK_FENCE_CENTER_FT - PARK_FENCE_LINE_FT) * fraction


BAG_PLANE_SUM_FT = 90.0 * math.sqrt(2.0)


def is_within_wall_sweep(spray_angle_deg: float) -> bool:
    angle = _require_finite_float(spray_angle_deg, 'spray_angle_deg')
    return WALL_SWEEP_MIN_DEG <= angle <= WALL_SWEEP_MAX_DEG


def is_fair_point(x: float, y: float) -> bool:
    """Return True if Statcast (x, y) lies on or inside the +-45 deg fair territory lines."""
    return y > 0.0 and abs(x) <= y + 1e-6


def evaluate_fair_ball_path(
    trajectory: 'BattedBallTrajectory',
) -> Tuple[bool, Optional[float]]:
    """
    Evaluate MLB fair/foul status from the continuous 3D trajectory path rather than
    only the final rest destination.

    Returns ``(is_fair, bag_crossing_t_s)``.
    """
    events = trajectory.events
    hr_evt = next((e for e in events if e.event_type == EVENT_OVER_WALL_HR), None)
    td_evt = next((e for e in events if e.event_type == EVENT_TOUCHDOWN), None)
    wall_evt = next((e for e in events if e.event_type == EVENT_WALL_HIT), None)

    if hr_evt is not None and (td_evt is None or hr_evt.t_s <= td_evt.t_s):
        return is_fair_point(hr_evt.pos[0], hr_evt.pos[1]), None

    if wall_evt is not None and (td_evt is None or wall_evt.t_s <= td_evt.t_s):
        return is_fair_point(wall_evt.pos[0], wall_evt.pos[1]), None

    if td_evt is not None:
        tx, ty, _ = td_evt.pos
        if ty > 0.0 and (abs(tx) + ty) >= BAG_PLANE_SUM_FT:
            return is_fair_point(tx, ty), None

        states = trajectory.states
        prev_s: Optional[BallState] = None
        for st in states:
            if st.t_s < td_evt.t_s - 1e-9:
                prev_s = st
                continue
            metric = abs(st.x) + st.y
            if st.y > 0.0 and metric >= BAG_PLANE_SUM_FT:
                if prev_s is not None and (abs(prev_s.x) + prev_s.y) < BAG_PLANE_SUM_FT:
                    prev_m = abs(prev_s.x) + prev_s.y
                    denom = metric - prev_m
                    alpha = (BAG_PLANE_SUM_FT - prev_m) / denom if denom > 1e-9 else 1.0
                    alpha = _clamp(alpha, 0.0, 1.0)
                    bx = prev_s.x + (st.x - prev_s.x) * alpha
                    by = prev_s.y + (st.y - prev_s.y) * alpha
                    bt = prev_s.t_s + (st.t_s - prev_s.t_s) * alpha
                    return is_fair_point(bx, by), bt
                return is_fair_point(st.x, st.y), st.t_s
            prev_s = st

        end = states[-1]
        return is_fair_point(end.x, end.y), None

    end = trajectory.states[-1]
    return is_fair_point(end.x, end.y), None


@dataclass(frozen=True)
class BallState:
    """
    Instantaneous 3D batted-ball state in stadium coordinates.

    Coordinate & spin conventions:
    - +x: toward right field (ft)
    - +y: toward center field (ft)
    - +z: upward elevation (ft)
    - +backspin_rpm: backspin (carry); -backspin_rpm: topspin (sink)
    - +sidespin_rpm: slice/fade toward +x (RF); -sidespin_rpm: hook/draw toward -x (LF)
    """

    x: float
    y: float
    z: float
    vx: float
    vy: float
    vz: float
    backspin_rpm: float
    sidespin_rpm: float
    t_s: float

    def __post_init__(self) -> None:
        for name in ('x', 'y', 'z', 'vx', 'vy', 'vz', 'backspin_rpm', 'sidespin_rpm', 't_s'):
            object.__setattr__(self, name, _require_finite_float(getattr(self, name), name))


@dataclass(frozen=True)
class TrajectoryEvent:
    """Discrete collision or terminal event along a batted-ball trajectory."""

    event_type: str
    t_s: float
    pos: Tuple[float, float, float]
    vel: Optional[Tuple[float, float, float]] = None
    normal: Optional[Tuple[float, float, float]] = None

    def __post_init__(self) -> None:
        if self.event_type not in TRAJECTORY_EVENT_TYPES:
            raise ValueError(f'Unsupported trajectory event_type: {self.event_type!r}')
        object.__setattr__(self, 't_s', _require_finite_float(self.t_s, 't_s'))
        object.__setattr__(self, 'pos', _require_vec3(self.pos, 'pos'))
        if self.vel is not None:
            object.__setattr__(self, 'vel', _require_vec3(self.vel, 'vel'))
        if self.normal is not None:
            object.__setattr__(self, 'normal', _require_vec3(self.normal, 'normal'))

    def to_wire_dict(self) -> Dict[str, Any]:
        """Compact JSON representation fitting the 4096-byte trace budget."""
        return {
            't': round(self.t_s, 3),
            'type': self.event_type,
            'p': [round(self.pos[0], 2), round(self.pos[1], 2), round(self.pos[2], 2)],
        }


@dataclass(frozen=True)
class BattedBallTrajectory:
    """Precomputed 3D trajectory segments and collision events for O(log N) queries."""

    states: Tuple[BallState, ...]
    events: Tuple[TrajectoryEvent, ...] = ()
    backspin_rpm: float = 0.0
    sidespin_rpm: float = 0.0

    def __post_init__(self) -> None:
        if not self.states:
            raise ValueError('BattedBallTrajectory requires at least one BallState')
        object.__setattr__(self, 'backspin_rpm', _require_finite_float(self.backspin_rpm, 'backspin_rpm'))
        object.__setattr__(self, 'sidespin_rpm', _require_finite_float(self.sidespin_rpm, 'sidespin_rpm'))

    def _interpolate_triplet(
        self,
        t: float,
        attrs: Tuple[str, str, str],
    ) -> Tuple[float, float, float]:
        t_val = _require_finite_float(t, 't')
        first = self.states[0]
        last = self.states[-1]
        if len(self.states) == 1 or t_val <= first.t_s:
            return (getattr(first, attrs[0]), getattr(first, attrs[1]), getattr(first, attrs[2]))
        if t_val >= last.t_s:
            return (getattr(last, attrs[0]), getattr(last, attrs[1]), getattr(last, attrs[2]))

        times = [state.t_s for state in self.states]
        idx = bisect_right(times, t_val)
        idx = max(1, min(len(self.states) - 1, idx))
        s0 = self.states[idx - 1]
        s1 = self.states[idx]
        dt = s1.t_s - s0.t_s
        if dt <= 1e-12:
            return (getattr(s1, attrs[0]), getattr(s1, attrs[1]), getattr(s1, attrs[2]))
        alpha = (t_val - s0.t_s) / dt
        return (
            getattr(s0, attrs[0]) + (getattr(s1, attrs[0]) - getattr(s0, attrs[0])) * alpha,
            getattr(s0, attrs[1]) + (getattr(s1, attrs[1]) - getattr(s0, attrs[1])) * alpha,
            getattr(s0, attrs[2]) + (getattr(s1, attrs[2]) - getattr(s0, attrs[2])) * alpha,
        )

    def position_at_t(self, t: float) -> Tuple[float, float, float]:
        return self._interpolate_triplet(t, ('x', 'y', 'z'))

    def velocity_at_t(self, t: float) -> Tuple[float, float, float]:
        return self._interpolate_triplet(t, ('vx', 'vy', 'vz'))

    def samples_until(
        self,
        t_end: Optional[float] = None,
        min_samples: int = MIN_TRACE_SAMPLES,
        max_samples: int = MAX_TRACE_SAMPLES,
    ) -> List[List[float]]:
        """Builds variable event-pinned [x, y, z, t] samples bounded to [min_samples, max_samples]."""
        lo = max(2, int(min_samples))
        hi = max(lo, int(max_samples))
        t0 = self.states[0].t_s
        end = self.states[-1].t_s if t_end is None else _require_finite_float(t_end, 't_end')
        end = max(t0, min(self.states[-1].t_s, end))
        span = end - t0

        if span <= 1e-9:
            px, py, pz = self.position_at_t(t0)
            return [[round(px, 2), round(py, 2), round(pz, 2), round(t0, 3)] for _ in range(lo)]

        base_count = min(hi, max(lo, lo + len(self.events) * 3))
        candidates = [t0 + span * (i / (base_count - 1)) for i in range(base_count)]
        for evt in self.events:
            if t0 < evt.t_s < end:
                candidates.append(evt.t_s)
        candidates.sort()

        tol = min(1e-4, span / (hi * 10.0))
        merged: List[float] = [t0]
        for cand in candidates[1:]:
            if cand >= end - tol:
                continue
            if cand - merged[-1] > tol:
                merged.append(cand)
        merged.append(end)

        # Enforce upper bound while keeping endpoints and event timestamps
        if len(merged) > hi:
            event_times = {evt.t_s for evt in self.events if t0 < evt.t_s < end}
            kept = [t0]
            step = (len(merged) - 2) / max(1, hi - 2)
            idx_set = {int(round(k * step)) for k in range(1, hi - 1)}
            for i in range(1, len(merged) - 1):
                if merged[i] in event_times or i in idx_set:
                    kept.append(merged[i])
            kept.append(end)
            while len(kept) > hi:
                # Drop earliest non-event interior sample
                drop_idx = next(
                    (i for i in range(1, len(kept) - 1) if kept[i] not in event_times),
                    1,
                )
                kept.pop(drop_idx)
            merged = kept

        samples: List[List[float]] = []
        for t_s in merged:
            px, py, pz = self.position_at_t(t_s)
            samples.append([round(px, 2), round(py, 2), round(pz, 2), round(t_s, 3)])
        return samples


def _fence_inward_normal(x: float, y: float) -> Tuple[float, float]:
    """Returns unit inward 2D normal (pointing back toward fair territory) at wall point (x, y)."""
    r = math.hypot(x, y)
    if r <= 1e-6:
        return (0.0, -1.0)
    phi = math.atan2(x, y)
    phi_deg = math.degrees(phi)
    abs_deg = abs(phi_deg)
    if abs_deg < 0.25 or abs_deg >= FOUL_LINE_DEG:
        return (-x / r, -y / r)
    dr_dphi = (-70.0 / math.radians(FOUL_LINE_DEG)) * (1.0 if phi_deg >= 0.0 else -1.0)
    sin_p = x / r
    cos_p = y / r
    tx = r * cos_p + dr_dphi * sin_p
    ty = -r * sin_p + dr_dphi * cos_p
    t_len = math.hypot(tx, ty)
    if t_len <= 1e-9:
        return (-x / r, -y / r)
    nx, ny = -ty / t_len, tx / t_len
    if nx * x + ny * y > 0.0:
        nx, ny = -nx, -ny
    return (nx, ny)


def _wall_clearance_signed(x: float, y: float) -> Optional[float]:
    """Signed radial excess outside the curved fence (positive => beyond wall) within ±48 deg."""
    if y <= 0.0 and abs(x) < 1e-6:
        return None
    phi_deg = math.degrees(math.atan2(x, y))
    if not (WALL_SWEEP_MIN_DEG <= phi_deg <= WALL_SWEEP_MAX_DEG):
        return None
    return math.hypot(x, y) - fence_distance_for_spray(phi_deg)


def _air_accel(
    vx: float,
    vy: float,
    vz: float,
    backspin_rpm: float,
    sidespin_rpm: float,
    heading_sin: float,
    heading_cos: float,
) -> Tuple[float, float, float]:
    """Dr. Alan Nathan 3D drag + Magnus + gravity acceleration in ft/s^2."""
    speed = math.sqrt(vx * vx + vy * vy + vz * vz)
    if speed <= 1e-6:
        return (0.0, 0.0, -G)

    # Spin vector in world frame: backspin about right-hand horizontal axis, sidespin about -z
    wx = backspin_rpm * RPM_TO_RAD_S * heading_cos
    wy = -backspin_rpm * RPM_TO_RAD_S * heading_sin
    wz = -sidespin_rpm * RPM_TO_RAD_S
    omega = math.sqrt(wx * wx + wy * wy + wz * wz)

    spin_factor = (BALL_RADIUS_FT * omega) / speed
    cd = CD_BASE + CD_SPIN_COEFF * spin_factor * spin_factor
    drag_k = NATHAN_K0 * cd * speed
    ax = -drag_k * vx
    ay = -drag_k * vy
    az = -G - drag_k * vz

    if omega > 1e-6:
        cl = min(CL_MAX, CL_SLOPE * spin_factor)
        # Direction of omega x v
        cx = wy * vz - wz * vy
        cy = wz * vx - wx * vz
        cz = wx * vy - wy * vx
        c_mag = math.sqrt(cx * cx + cy * cy + cz * cz)
        if c_mag > 1e-6:
            mag_accel = NATHAN_K0 * cl * speed * speed
            scale = mag_accel / c_mag
            ax += cx * scale
            ay += cy * scale
            az += cz * scale

    return (ax, ay, az)


def _rk2_step(
    state: Tuple[float, float, float, float, float, float, float, float],
    dt: float,
    heading_sin: float,
    heading_cos: float,
) -> Tuple[float, float, float, float, float, float, float, float]:
    """Advances (x, y, z, vx, vy, vz, backspin, sidespin) over dt via RK2 midpoint."""
    x, y, z, vx, vy, vz, bs, ss = state
    ax1, ay1, az1 = _air_accel(vx, vy, vz, bs, ss, heading_sin, heading_cos)
    half_dt = 0.5 * dt
    vx_m = vx + ax1 * half_dt
    vy_m = vy + ay1 * half_dt
    vz_m = vz + az1 * half_dt
    decay_m = math.exp(-SPIN_DECAY_PER_S * half_dt)
    ax2, ay2, az2 = _air_accel(vx_m, vy_m, vz_m, bs * decay_m, ss * decay_m, heading_sin, heading_cos)

    decay = math.exp(-SPIN_DECAY_PER_S * dt)
    return (
        x + vx_m * dt,
        y + vy_m * dt,
        z + vz_m * dt,
        vx + ax2 * dt,
        vy + ay2 * dt,
        vz + az2 * dt,
        bs * decay,
        ss * decay,
    )


def _bisect_crossing(
    prev_state: Tuple[float, float, float, float, float, float, float, float],
    dt: float,
    heading_sin: float,
    heading_cos: float,
    predicate: Any,
) -> Tuple[float, Tuple[float, float, float, float, float, float, float, float]]:
    """Bisects within [0, dt] to locate the earliest boundary crossing time frac * dt."""
    lo, hi = 0.0, dt
    hi_state = _rk2_step(prev_state, dt, heading_sin, heading_cos)
    for _ in range(9):
        mid = 0.5 * (lo + hi)
        mid_state = _rk2_step(prev_state, mid, heading_sin, heading_cos)
        if predicate(mid_state):
            hi = mid
            hi_state = mid_state
        else:
            lo = mid
    return hi, hi_state


def _append_ground_roll(
    x: float,
    y: float,
    vx: float,
    vy: float,
    bs: float,
    ss: float,
    t_start: float,
    wall_enabled: bool,
    wall_hits_left: int,
    states_out: List[BallState],
    events_out: List[TrajectoryEvent],
) -> None:
    """Appends closed-form Coulomb rolling deceleration (plus wall-base rebound if reached)."""
    speed_xy = math.hypot(vx, vy)
    a_roll = TURF_FRICTION_COEFF * G
    if speed_xy <= 0.25 or a_roll <= 1e-6:
        states_out.append(BallState(x, y, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, t_start))
        events_out.append(TrajectoryEvent(EVENT_REST, t_start, (x, y, 0.0), (0.0, 0.0, 0.0)))
        return

    ux, uy = vx / speed_xy, vy / speed_xy
    t_roll = speed_xy / a_roll
    d_roll = (speed_xy * speed_xy) / (2.0 * a_roll)

    # Check whether rolling path reaches the curved ±48 deg wall base
    wall_hit_t: Optional[float] = None
    if wall_enabled and wall_hits_left > 0:
        for k in range(1, 25):
            tau = t_roll * (k / 24.0)
            dist_k = speed_xy * tau - 0.5 * a_roll * tau * tau
            xk, yk = x + ux * dist_k, y + uy * dist_k
            excess = _wall_clearance_signed(xk, yk)
            if excess is not None and excess >= 0.0:
                # Bisect exact wall crossing along analytic roll
                lo_t, hi_t = t_roll * ((k - 1) / 24.0), tau
                for _ in range(8):
                    mid_t = 0.5 * (lo_t + hi_t)
                    dm = speed_xy * mid_t - 0.5 * a_roll * mid_t * mid_t
                    ex_m = _wall_clearance_signed(x + ux * dm, y + uy * dm)
                    if ex_m is not None and ex_m >= 0.0:
                        hi_t = mid_t
                    else:
                        lo_t = mid_t
                wall_hit_t = hi_t
                break

    if wall_hit_t is not None:
        # Emit intermediate roll state before wall impact
        for frac in (0.5,):
            tau = wall_hit_t * frac
            dist = speed_xy * tau - 0.5 * a_roll * tau * tau
            v_tau = max(0.0, speed_xy - a_roll * tau)
            states_out.append(BallState(x + ux * dist, y + uy * dist, 0.0, ux * v_tau, uy * v_tau, 0.0, 0.0, 0.0, t_start + tau))

        d_hit = speed_xy * wall_hit_t - 0.5 * a_roll * wall_hit_t * wall_hit_t
        xh, yh = x + ux * d_hit, y + uy * d_hit
        v_hit = max(0.0, speed_xy - a_roll * wall_hit_t)
        vxh, vyh = ux * v_hit, uy * v_hit
        t_hit = t_start + wall_hit_t
        nx, ny = _fence_inward_normal(xh, yh)
        vn = vxh * nx + vyh * ny
        if vn < 0.0:
            vxh = (vxh - (1.0 + WALL_COR_NORMAL) * vn * nx) * WALL_TANGENT_DAMP
            vyh = (vyh - (1.0 + WALL_COR_NORMAL) * vn * ny) * WALL_TANGENT_DAMP
        else:
            vxh *= -WALL_COR_NORMAL
            vyh *= -WALL_COR_NORMAL
        xh += nx * 0.05
        yh += ny * 0.05
        states_out.append(BallState(xh, yh, 0.0, vxh, vyh, 0.0, 0.0, 0.0, t_hit))
        events_out.append(TrajectoryEvent(EVENT_WALL_HIT, t_hit, (xh, yh, 0.0), (vxh, vyh, 0.0), (nx, ny, 0.0)))
        _append_ground_roll(xh, yh, vxh, vyh, 0.0, 0.0, t_hit, wall_enabled, wall_hits_left - 1, states_out, events_out)
        return

    for k in range(1, 10):
        tau = t_roll * (k / 10.0)
        dist = speed_xy * tau - 0.5 * a_roll * tau * tau
        v_tau = max(0.0, speed_xy - a_roll * tau)
        states_out.append(BallState(x + ux * dist, y + uy * dist, 0.0, ux * v_tau, uy * v_tau, 0.0, 0.0, 0.0, t_start + tau))

    x_end = x + ux * d_roll
    y_end = y + uy * d_roll
    t_end = t_start + t_roll
    states_out.append(BallState(x_end, y_end, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, t_end))
    events_out.append(TrajectoryEvent(EVENT_REST, t_end, (x_end, y_end, 0.0), (0.0, 0.0, 0.0)))


def _integrate_batted_ball_impl(
    ev: float,
    launch: float,
    spray: float,
    backspin_rpm: float,
    sidespin_rpm: float,
    contact_h: float,
    initial_state: Optional[BallState],
    start_time_s: float,
    wall_enabled: bool,
) -> BattedBallTrajectory:
    if initial_state is not None:
        cur = (
            initial_state.x,
            initial_state.y,
            max(0.0, initial_state.z),
            initial_state.vx,
            initial_state.vy,
            initial_state.vz,
            initial_state.backspin_rpm,
            initial_state.sidespin_rpm,
        )
        t_cur = _require_finite_float(start_time_s, 'start_time_s')
        h_speed = math.hypot(cur[3], cur[4])
        if h_speed > 1e-6:
            heading_sin, heading_cos = cur[3] / h_speed, cur[4] / h_speed
        else:
            phi = math.radians(spray)
            heading_sin, heading_cos = math.sin(phi), math.cos(phi)
    else:
        theta = math.radians(launch)
        phi = math.radians(spray)
        heading_sin = math.sin(phi)
        heading_cos = math.cos(phi)
        v0 = ev * MPH_TO_FPS
        v0xy = v0 * math.cos(theta)
        cur = (
            0.0,
            0.0,
            contact_h,
            v0xy * heading_sin,
            v0xy * heading_cos,
            v0 * math.sin(theta),
            backspin_rpm,
            sidespin_rpm,
        )
        t_cur = _require_finite_float(start_time_s, 'start_time_s')

    states: List[BallState] = [BallState(*cur, t_cur)]
    events: List[TrajectoryEvent] = []
    touchdown_seen = cur[2] <= 1e-6 and cur[5] <= 0.0
    bounces = 0
    wall_hits = 0
    hr_crossed = False
    t_limit = t_cur + MAX_FLIGHT_TIME_S
    dt_base = AIR_STEP_DT

    for _ in range(int(MAX_FLIGHT_TIME_S / AIR_STEP_DT) + 32):
        if t_cur >= t_limit:
            break
        dt_rem = min(dt_base, t_limit - t_cur)
        sub_iters = 0
        while dt_rem > 1e-5 and sub_iters < 4:
            sub_iters += 1
            nxt = _rk2_step(cur, dt_rem, heading_sin, heading_cos)
            hit_ground = nxt[2] <= 0.0 and (cur[2] > 0.0 or cur[5] < 0.0)
            excess_wall = _wall_clearance_signed(nxt[0], nxt[1]) if (wall_enabled and not hr_crossed and wall_hits < MAX_WALL_IMPACTS) else None
            hit_wall = excess_wall is not None and excess_wall >= 0.0

            if not hit_ground and not hit_wall:
                cur = nxt
                t_cur += dt_rem
                states.append(BallState(*cur, t_cur))
                dt_rem = 0.0
                continue

            # Earliest time-of-impact sub-stepping between ground and wall crossings
            t_ground = dt_rem + 1.0
            g_state = nxt
            if hit_ground:
                t_ground, g_state = _bisect_crossing(cur, dt_rem, heading_sin, heading_cos, lambda st: st[2] <= 0.0)

            t_wall = dt_rem + 1.0
            w_state = nxt
            if hit_wall:
                t_wall, w_state = _bisect_crossing(
                    cur,
                    dt_rem,
                    heading_sin,
                    heading_cos,
                    lambda st: (_wall_clearance_signed(st[0], st[1]) or -1.0) >= 0.0,
                )

            if hit_ground and t_ground <= t_wall:
                t_hit = t_cur + t_ground
                gx, gy, _, gvx, gvy, gvz, gbs, gss = g_state
                r_hit = math.hypot(gx, gy)
                phi_hit = math.degrees(math.atan2(gx, gy)) if r_hit > 1e-6 else 0.0
                in_dirt = (
                    (INFIELD_GRASS_INNER_RADIUS_FT <= r_hit <= INFIELD_DIRT_RADIUS_FT)
                    or (is_within_wall_sweep(phi_hit) and r_hit >= fence_distance_for_spray(phi_hit) - WARNING_TRACK_WIDTH_FT)
                )
                cor_v = (0.42 if in_dirt else 0.34)
                if in_dirt:
                    cor_h = min(0.90, COR_HORIZONTAL_DIRT + 0.12 * max(0.0, 1.0 - abs(gvz) / 35.0))
                else:
                    # Shallow grass skips retain higher horizontal momentum than steep choppers
                    cor_h = min(0.94, 0.74 + 0.18 * max(0.0, 1.0 - abs(gvz) / 35.0))
                vz_reb = abs(gvz) * cor_v
                vx_reb = gvx * cor_h
                vy_reb = gvy * cor_h
                states.append(BallState(gx, gy, 0.0, gvx, gvy, gvz, gbs, gss, t_hit))
                evt_type = EVENT_TOUCHDOWN if not touchdown_seen else EVENT_BOUNCE
                touchdown_seen = True
                events.append(TrajectoryEvent(evt_type, t_hit, (gx, gy, 0.0), (vx_reb, vy_reb, vz_reb), (0.0, 0.0, 1.0)))

                apex_est = (vz_reb * vz_reb) / (2.0 * G)
                bounces += 1
                if hr_crossed or apex_est < HOP_CUTOFF_APEX_FT or bounces >= MAX_AIR_BOUNCES:
                    if not hr_crossed:
                        _append_ground_roll(
                            gx, gy, vx_reb * SKID_TO_ROLL_FACTOR, vy_reb * SKID_TO_ROLL_FACTOR,
                            0.0, 0.0, t_hit, wall_enabled, MAX_WALL_IMPACTS - wall_hits, states, events,
                        )
                    else:
                        events.append(TrajectoryEvent(EVENT_REST, t_hit, (gx, gy, 0.0), (0.0, 0.0, 0.0)))
                    return BattedBallTrajectory(
                        states=tuple(states),
                        events=tuple(events),
                        backspin_rpm=backspin_rpm,
                        sidespin_rpm=sidespin_rpm,
                    )

                cur = (gx, gy, 1e-4, vx_reb, vy_reb, vz_reb, gbs * 0.5, gss * 0.5)
                t_cur = t_hit
                dt_rem -= t_ground
            else:
                t_hit = t_cur + t_wall
                wx, wy, wz, wvx, wvy, wvz, wbs, wss = w_state
                wz = max(0.0, wz)
                if wz > WALL_TOTAL_HEIGHT_FT:
                    hr_crossed = True
                    states.append(BallState(wx, wy, wz, wvx, wvy, wvz, wbs, wss, t_hit))
                    events.append(TrajectoryEvent(EVENT_OVER_WALL_HR, t_hit, (wx, wy, wz), (wvx, wvy, wvz)))
                    cur = (wx, wy, wz, wvx, wvy, wvz, wbs, wss)
                    t_cur = t_hit
                    dt_rem -= t_wall
                    continue

                nx, ny = _fence_inward_normal(wx, wy)
                vn = wvx * nx + wvy * ny
                if vn < 0.0:
                    wvx = (wvx - (1.0 + WALL_COR_NORMAL) * vn * nx) * WALL_TANGENT_DAMP
                    wvy = (wvy - (1.0 + WALL_COR_NORMAL) * vn * ny) * WALL_TANGENT_DAMP
                wvz = wvz * WALL_VERT_DAMP
                wx += nx * 0.05
                wy += ny * 0.05
                wall_hits += 1
                h_spd = math.hypot(wvx, wvy)
                if h_spd > 1e-6:
                    heading_sin, heading_cos = wvx / h_spd, wvy / h_spd
                states.append(BallState(wx, wy, wz, wvx, wvy, wvz, wbs * 0.3, wss * 0.3, t_hit))
                events.append(TrajectoryEvent(EVENT_WALL_HIT, t_hit, (wx, wy, wz), (wvx, wvy, wvz), (nx, ny, 0.0)))
                cur = (wx, wy, wz, wvx, wvy, wvz, wbs * 0.3, wss * 0.3)
                t_cur = t_hit
                dt_rem -= t_wall

        if dt_rem > 1e-5:
            cur = _rk2_step(cur, dt_rem, heading_sin, heading_cos)
            t_cur += dt_rem
            states.append(BallState(*cur, max(t_cur, states[-1].t_s)))

    if not events or events[-1].event_type != EVENT_REST:
        last = states[-1]
        events.append(TrajectoryEvent(EVENT_REST, last.t_s, (last.x, last.y, last.z), (last.vx, last.vy, last.vz)))

    return BattedBallTrajectory(
        states=tuple(states),
        events=tuple(events),
        backspin_rpm=backspin_rpm,
        sidespin_rpm=sidespin_rpm,
    )


@lru_cache(maxsize=2048)
def _integrate_cached(
    ev: float,
    launch: float,
    spray: float,
    backspin_rpm: float,
    sidespin_rpm: float,
    contact_h: float,
    start_time_s: float,
    wall_enabled: bool,
) -> BattedBallTrajectory:
    return _integrate_batted_ball_impl(
        ev=ev,
        launch=launch,
        spray=spray,
        backspin_rpm=backspin_rpm,
        sidespin_rpm=sidespin_rpm,
        contact_h=contact_h,
        initial_state=None,
        start_time_s=start_time_s,
        wall_enabled=wall_enabled,
    )


def integrate_batted_ball(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    spray_angle_deg: float,
    backspin_rpm: float = 0.0,
    sidespin_rpm: float = 0.0,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    initial_state: Optional[BallState] = None,
    start_time_s: float = 0.0,
    wall_enabled: bool = True,
) -> BattedBallTrajectory:
    """Integrates a continuous 3D batted-ball path with Nathan drag/Magnus and ground/wall collisions."""
    ev = _clamp(_require_finite_float(exit_velocity_mph, 'exit_velocity_mph'), 20.0, 125.0)
    launch = _clamp(_require_finite_float(launch_angle_deg, 'launch_angle_deg'), -30.0, 88.5)
    spray = _clamp(_require_finite_float(spray_angle_deg, 'spray_angle_deg'), -180.0, 180.0)
    bs = _clamp(_require_finite_float(backspin_rpm, 'backspin_rpm'), -3500.0, 5000.0)
    ss = _clamp(_require_finite_float(sidespin_rpm, 'sidespin_rpm'), -3000.0, 3000.0)
    contact_h = _clamp(_require_finite_float(contact_height_ft, 'contact_height_ft'), 0.0, 6.0)
    t0 = _require_finite_float(start_time_s, 'start_time_s')

    if initial_state is None:
        return _integrate_cached(
            round(ev, 2),
            round(launch, 2),
            round(spray, 2),
            round(bs, 1),
            round(ss, 1),
            round(contact_h, 3),
            round(t0, 4),
            bool(wall_enabled),
        )
    return _integrate_batted_ball_impl(
        ev=ev,
        launch=launch,
        spray=spray,
        backspin_rpm=bs,
        sidespin_rpm=ss,
        contact_h=contact_h,
        initial_state=initial_state,
        start_time_s=t0,
        wall_enabled=bool(wall_enabled),
    )


def append_deflection(
    trajectory: BattedBallTrajectory,
    t_deflect: float,
    deflected_vel: Tuple[float, float, float],
    deflected_spin: Tuple[float, float],
    wall_enabled: bool = True,
) -> BattedBallTrajectory:
    """Truncates trajectory at t_deflect, appends a DEFLECT event, and integrates from the new state."""
    t_d = _require_finite_float(t_deflect, 't_deflect')
    t_d = max(trajectory.states[0].t_s, min(trajectory.states[-1].t_s, t_d))
    px, py, pz = trajectory.position_at_t(t_d)
    vx, vy, vz = _require_vec3(deflected_vel, 'deflected_vel')
    bs = _clamp(_require_finite_float(deflected_spin[0], 'deflected_spin[0]'), -3500.0, 5000.0)
    ss = _clamp(_require_finite_float(deflected_spin[1], 'deflected_spin[1]'), -3000.0, 3000.0)

    head_states = [s for s in trajectory.states if s.t_s < t_d]
    head_events = [e for e in trajectory.events if e.t_s < t_d]
    deflect_state = BallState(px, py, max(0.0, pz), vx, vy, vz, bs, ss, t_d)
    deflect_evt = TrajectoryEvent(EVENT_DEFLECT, t_d, (px, py, max(0.0, pz)), (vx, vy, vz))

    tail = _integrate_batted_ball_impl(
        ev=90.0,
        launch=0.0,
        spray=0.0,
        backspin_rpm=bs,
        sidespin_rpm=ss,
        contact_h=max(0.0, pz),
        initial_state=deflect_state,
        start_time_s=t_d,
        wall_enabled=bool(wall_enabled),
    )
    combined_states = tuple(head_states) + tail.states
    combined_events = tuple(head_events) + (deflect_evt,) + tail.events
    return BattedBallTrajectory(
        states=combined_states,
        events=combined_events,
        backspin_rpm=trajectory.backspin_rpm,
        sidespin_rpm=trajectory.sidespin_rpm,
    )


BALL_FLIGHT_TRACE_ENABLED = os.environ.get(
    'BALL_FLIGHT_TRACE_ENABLED', '1'
).strip().lower() not in ('0', 'false', 'off', 'no')


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _as_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _drag_coefficient(launch_angle_deg: float) -> float:
    if launch_angle_deg <= 45.0:
        return DRAG_K_AT_45
    if launch_angle_deg >= 70.0:
        return DRAG_K_AT_70
    span = 70.0 - 45.0
    t = (launch_angle_deg - 45.0) / span
    return DRAG_K_AT_45 + (DRAG_K_AT_70 - DRAG_K_AT_45) * t


def solve_ground_motion(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    v_xy: Optional[float] = None,
    v_z: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Kinematic ground motion solver based on Dr. Alan Nathan's equations:
    - Phase 1: Descent to first impact with z = 0.
    - Phase 2: Multi-hop skip bounces using vertical and horizontal COR.
    - Phase 3: Coulomb turf friction rolling deceleration.
    """
    if v_xy is not None and v_z is not None:
        v0xy = float(v_xy)
        v0z = float(v_z)
        t_descent = 0.0
        d_descent = 0.0
        vz_impact = abs(v0z)
        vxy_current = v0xy
    else:
        theta = math.radians(launch_angle_deg)
        v0 = exit_velocity_mph * MPH_TO_FPS
        v0z = v0 * math.sin(theta)
        v0xy = v0 * math.cos(theta) * AIR_DRAG_GROUND_FACTOR

        discriminant = v0z * v0z + 2.0 * G * contact_height_ft
        t_descent = (v0z + math.sqrt(max(0.0, discriminant))) / G
        d_descent = v0xy * t_descent
        vz_impact = -(v0z - G * t_descent)
        vxy_current = v0xy

    cor_v = COR_VERTICAL_DIRT if launch_angle_deg < 0.0 else COR_VERTICAL_GRASS
    cor_h = COR_HORIZONTAL_DIRT if launch_angle_deg < 0.0 else COR_HORIZONTAL_GRASS

    vz_current = vz_impact
    hops = []
    max_hops = 3
    while len(hops) < max_hops:
        vz_hop = vz_current * cor_v
        vxy_hop = vxy_current * cor_h
        apex_ft = (vz_hop * vz_hop) / (2.0 * G)
        if apex_ft < HOP_CUTOFF_APEX_FT:
            break
        t_hop = (2.0 * vz_hop) / G
        d_hop = vxy_hop * t_hop
        hops.append({
            'vz_rebound': vz_hop,
            'vxy_rebound': vxy_hop,
            'apex_ft': apex_ft,
            'duration_s': t_hop,
            'distance_ft': d_hop,
        })
        vz_current = vz_hop
        vxy_current = vxy_hop

    a_roll = TURF_FRICTION_COEFF * G
    v_roll0 = vxy_current * SKID_TO_ROLL_FACTOR
    t_roll = v_roll0 / a_roll if a_roll > 1e-6 else 0.0
    d_roll = (v_roll0 * v_roll0) / (2.0 * a_roll) if a_roll > 1e-6 else 0.0

    d_total = d_descent + sum(h['distance_ft'] for h in hops) + d_roll
    t_total = t_descent + sum(h['duration_s'] for h in hops) + t_roll

    return {
        'v0z': v0z,
        'v0xy': v0xy,
        't_descent': t_descent,
        'd_descent': d_descent,
        'vz_impact': vz_impact,
        'hops': hops,
        'a_roll': a_roll,
        'v_roll0': v_roll0,
        't_roll': t_roll,
        'd_roll': d_roll,
        'd_total': d_total,
        't_total': t_total,
    }


def solve_air_motion(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
) -> Dict[str, Any]:
    """
    Calibrated airborne projectile solver with launch-angle drag, hang factor,
    effective gravity, apex height, and landing impact velocity vectors.
    """
    ev = _clamp(float(exit_velocity_mph), 30.0, 125.0)
    launch = _clamp(float(launch_angle_deg), -30.0, 85.0)
    contact_h = _clamp(float(contact_height_ft), 0.0, 6.0)

    theta = math.radians(launch)
    v0 = ev * MPH_TO_FPS
    v0z = v0 * math.sin(theta)
    v0xy = v0 * math.cos(theta)

    discriminant = v0z * v0z + 2.0 * G * contact_h
    t_vac = (v0z + math.sqrt(max(0.0, discriminant))) / G
    t_vac = max(t_vac, 0.05)

    hang_factor = (
        1.0
        - 0.008 * max(0.0, launch - 45.0)
        - 0.0002 * max(0.0, 95.0 - ev)
    )
    hang_factor = _clamp(hang_factor, 0.80, 1.05)
    t_hang = _clamp(t_vac * hang_factor, 0.05, 7.0)

    if abs(v0xy) < 1e-6:
        d_landing = 0.0
        travel = 0.0
        c = 0.0
        v_impact_xy = 0.0
    else:
        k = _drag_coefficient(launch)
        d_landing = (v0xy / k) * (1.0 - math.exp(-k * t_hang))
        travel = v0xy * t_hang
        c = _clamp(1.0 - d_landing / travel, 0.0, 0.95) if travel > 1e-6 else 0.0
        v_impact_xy = v0xy * math.exp(-k * t_hang)

    g_eff = 2.0 * (contact_h + v0z * t_hang) / (t_hang * t_hang)
    g_eff = _clamp(g_eff, 1.0, 250.0)
    v_impact_z = -(v0z - g_eff * t_hang)

    apex_height = contact_h
    if v0z > 0.0:
        apex_height += (v0z * v0z) / (2.0 * g_eff)

    return {
        'exit_velocity_mph': ev,
        'launch_angle_deg': launch,
        'contact_height_ft': contact_h,
        'v0z': v0z,
        'v0xy': v0xy,
        't_hang': t_hang,
        'd_landing': d_landing,
        'travel': travel,
        'c': c,
        'g_eff': g_eff,
        'apex_height': apex_height,
        'v_impact_xy': v_impact_xy,
        'v_impact_z': v_impact_z,
    }


def _sample_air_at_time(
    air_motion: Dict[str, Any],
    t: float,
) -> tuple[float, float]:
    """Samples horizontal distance s and elevation z along an airborne arc at time t."""
    contact_h = air_motion['contact_height_ft']
    t_hang = air_motion['t_hang']
    if t <= 0.0:
        return 0.0, contact_h
    if t >= t_hang:
        return air_motion['d_landing'], 0.0
    u = t / t_hang
    s = air_motion['travel'] * u * (1.0 - air_motion['c'] * u)
    z = contact_h + air_motion['v0z'] * t - 0.5 * air_motion['g_eff'] * t * t
    return s, max(0.0, z)


def ground_transit_time(motion: Dict[str, Any], distance_ft: float) -> float:
    """
    Computes exact kinematic time to reach target distance across the 3 phases:
    - Phase 1: Airborne Descent - t_descent, d_descent
    - Phase 2: Multi-hop skips - motion[hops]
    - Phase 3: Turf roll - v_roll0, a_roll
    """
    target_d = max(0.0, float(distance_ft))
    v0xy = max(1e-3, motion['v0xy'])
    t_desc = motion['t_descent']
    d_desc = motion['d_descent']

    if target_d <= d_desc:
        return _clamp(target_d / v0xy, 0.05, 12.0)

    cur_d = d_desc
    cur_t = t_desc

    for hop in motion['hops']:
        dh = hop['distance_ft']
        th = hop['duration_s']
        vh = max(1e-3, hop['vxy_rebound'])
        if target_d <= cur_d + dh:
            return _clamp(cur_t + (target_d - cur_d) / vh, 0.05, 12.0)
        cur_d += dh
        cur_t += th

    rem_d = target_d - cur_d
    v_roll0 = motion['v_roll0']
    a_roll = motion['a_roll']
    if a_roll > 1e-6 and v_roll0 > 1e-6:
        disc = max(0.0, v_roll0 * v_roll0 - 2.0 * a_roll * rem_d)
        tau = (v_roll0 - math.sqrt(disc)) / a_roll
        cur_t += tau
    return _clamp(cur_t, 0.05, 12.0)


def _sample_ground_at_time(
    motion: Dict[str, Any],
    contact_height_ft: float,
    t: float,
) -> tuple[float, float]:
    t_desc = motion['t_descent']
    v0xy = motion['v0xy']
    v0z = motion['v0z']

    if t <= t_desc:
        s = v0xy * t
        z = max(0.0, contact_height_ft + v0z * t - 0.5 * G * t * t)
        return s, z

    cur_t = t_desc
    cur_d = motion['d_descent']
    for hop in motion['hops']:
        th = hop['duration_s']
        dh = hop['distance_ft']
        vh = hop['vxy_rebound']
        vzh = hop['vz_rebound']
        if t <= cur_t + th:
            dt = t - cur_t
            s = cur_d + vh * dt
            z = max(0.0, vzh * dt - 0.5 * G * dt * dt)
            return s, z
        cur_t += th
        cur_d += dh

    dt = t - cur_t
    a_roll = motion['a_roll']
    v_roll0 = motion['v_roll0']
    s = cur_d + v_roll0 * dt - 0.5 * a_roll * dt * dt
    return s, 0.0


def _build_monotonic_ground_times(
    motion: Dict[str, Any],
    transit_time_s: float,
    sample_count: int = TRACE_SAMPLE_COUNT,
) -> list[float]:
    """
    Constructs a strictly non-decreasing sequence of sample times from t=0 to t=transit_time_s.
    Captures the initial airborne descent touchdown and first hop apex while guaranteeing
    strictly monotonic distances and smooth rolling without time or position inversions.
    """
    t_desc = motion['t_descent']
    hops = motion['hops']
    t_samples = [0.0] * sample_count

    if hops and transit_time_s > t_desc + 0.05:
        t_hop1 = hops[0]['duration_s']
        if transit_time_s >= t_desc + t_hop1 + 0.1:
            t_samples[1] = 0.5 * t_desc
            t_samples[2] = t_desc
            t_samples[3] = t_desc + 0.5 * t_hop1
            t_samples[4] = t_desc + t_hop1
            t_rem_start = t_samples[4]
            denom = max(1, sample_count - 1 - 4)
            for k in range(5, sample_count):
                t_samples[k] = t_rem_start + (k - 4) * (transit_time_s - t_rem_start) / denom
            return t_samples
        elif transit_time_s > t_desc:
            t_samples[1] = 0.5 * t_desc
            t_samples[2] = t_desc
            t_rem_start = t_desc
            denom = max(1, sample_count - 1 - 2)
            for k in range(3, sample_count):
                t_samples[k] = t_rem_start + (k - 2) * (transit_time_s - t_rem_start) / denom
            return t_samples

    dt = transit_time_s / max(1, sample_count - 1)
    for k in range(sample_count):
        t_samples[k] = k * dt
    return t_samples


def _generate_ground_samples(
    motion: Dict[str, Any],
    contact_height_ft: float,
    sin_phi: float,
    cos_phi: float,
    sample_count: int,
    distance_ft: float,
    transit_time_s: float,
) -> list:
    times = _build_monotonic_ground_times(motion, transit_time_s, sample_count)
    samples = []
    for k, t in enumerate(times):
        if k == 0:
            samples.append([0.0, 0.0, round(contact_height_ft, 2), 0.0])
        elif k == sample_count - 1:
            samples.append([
                round(distance_ft * sin_phi, 1),
                round(distance_ft * cos_phi, 1),
                0.0,
                round(transit_time_s, 3),
            ])
        else:
            s, z = _sample_ground_at_time(motion, contact_height_ft, t)
            samples.append([
                round(s * sin_phi, 2),
                round(s * cos_phi, 2),
                round(z, 2),
                round(t, 3),
            ])

    return samples

'''
The primary inputs to compute_batted_ball_geometry() and compute_batted_ball_trace() are:

- exit_velocity_mph
- launch_angle_deg
- spray_angle_deg
- contact_height_ft (optional, defaults to 3.0 ft)

'''


def default_spin_for_launch(
    launch_angle_deg: float,
    spray_angle_deg: float = 0.0,
) -> Tuple[float, float]:
    """Fallback Statcast-like spin (backspin_rpm, sidespin_rpm) when Bat spin is omitted."""
    _ = spray_angle_deg
    la = float(launch_angle_deg)
    if la <= 3.0:
        return (_clamp(65.0 * (la - 3.0), -1200.0, 0.0), 0.0)
    if la < 12.0:
        return ((la - 3.0) / 9.0 * 1276.0, 0.0)
    return (_clamp(700.0 + 48.0 * la, -1200.0, 3200.0), 0.0)


def build_flight_motion_dict(
    exit_velocity_mph: float,
    launch_angle_deg: float,
    spray_angle_deg: float,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    backspin_rpm: Optional[float] = None,
    sidespin_rpm: Optional[float] = None,
    trajectory: Optional[BattedBallTrajectory] = None,
    wall_enabled: bool = True,
) -> Dict[str, Any]:
    """Builds the shared continuous 3D motion dictionary backed by integrate_batted_ball."""
    ev = _clamp(float(exit_velocity_mph), 20.0, 125.0)
    launch = _clamp(float(launch_angle_deg), -30.0, 88.5)
    spray = _clamp(float(spray_angle_deg), -180.0, 180.0)
    contact_h = _clamp(float(contact_height_ft), 0.0, 6.0)
    def_bs, def_ss = default_spin_for_launch(launch, spray)
    bs = def_bs if backspin_rpm is None else float(backspin_rpm)
    ss = def_ss if sidespin_rpm is None else float(sidespin_rpm)

    traj = trajectory if trajectory is not None else integrate_batted_ball(
        ev,
        launch,
        spray,
        backspin_rpm=bs,
        sidespin_rpm=ss,
        contact_height_ft=contact_h,
        wall_enabled=wall_enabled,
    )

    td_evt = next((e for e in traj.events if e.event_type == EVENT_TOUCHDOWN), None)
    wall_evt = next((e for e in traj.events if e.event_type == EVENT_WALL_HIT), None)
    hr_evt = next((e for e in traj.events if e.event_type == EVENT_OVER_WALL_HR), None)
    rest_evt = traj.events[-1] if traj.events else None

    last_state = traj.states[-1]
    t_total = rest_evt.t_s if rest_evt is not None else last_state.t_s
    end_x, end_y = (rest_evt.pos[0], rest_evt.pos[1]) if rest_evt is not None else (last_state.x, last_state.y)
    d_total = math.hypot(end_x, end_y)

    if td_evt is not None:
        t_hang = td_evt.t_s
        d_landing = math.hypot(td_evt.pos[0], td_evt.pos[1])
        imp_vx, imp_vy, imp_vz = traj.velocity_at_t(max(0.0, t_hang - 1e-4))
    elif wall_evt is not None:
        t_hang = wall_evt.t_s
        d_landing = math.hypot(wall_evt.pos[0], wall_evt.pos[1])
        imp_vx, imp_vy, imp_vz = traj.velocity_at_t(max(0.0, t_hang - 1e-4))
    else:
        t_hang = t_total
        d_landing = d_total
        imp_vx, imp_vy, imp_vz = last_state.vx, last_state.vy, last_state.vz

    apex_height = max(s.z for s in traj.states)

    def position_at_t(t: float) -> Tuple[float, float]:
        px, py, pz = traj.position_at_t(t)
        return (math.hypot(px, py), pz)

    return {
        'exit_velocity_mph': round(ev, 1),
        'launch_angle_deg': round(launch, 1),
        'spray_angle_deg': round(spray, 1),
        'contact_height_ft': contact_h,
        't_hang': round(t_hang, 3),
        'landing_distance_ft': round(d_landing, 1),
        'total_distance_ft': round(d_total, 1),
        'apex_height_ft': round(apex_height, 1),
        'v_impact_xy': round(math.hypot(imp_vx, imp_vy), 1),
        'v_impact_z': round(abs(imp_vz), 1),
        't_total': round(t_total, 3),
        'backspin_rpm': round(traj.backspin_rpm, 1),
        'sidespin_rpm': round(traj.sidespin_rpm, 1),
        'trajectory': traj,
        'events': traj.events,
        'wall_hit_event': wall_evt,
        'hr_event': hr_evt,
        'touchdown_event': td_evt,
        'rest_event': rest_evt,
        'position_at_t': position_at_t,
        'position_3d_at_t': traj.position_at_t,
        'velocity_at_t': traj.velocity_at_t,
    }


def compute_batted_ball_geometry(
    exit_velocity_mph: Any,
    launch_angle_deg: Any,
    spray_angle_deg: Any,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    sample_count: Optional[int] = None,
    backspin_rpm: Optional[float] = None,
    sidespin_rpm: Optional[float] = None,
    wall_enabled: bool = True,
    trajectory: Optional[BattedBallTrajectory] = None,
) -> Optional[Dict[str, Any]]:
    """Computes landing geometry and event-pinned samples from the 3D trajectory solver."""
    ev = _as_float(exit_velocity_mph)
    launch = _as_float(launch_angle_deg)
    spray = _as_float(spray_angle_deg)
    if ev is None or launch is None or spray is None:
        return None
    if isinstance(exit_velocity_mph, bool) or isinstance(launch_angle_deg, bool) or isinstance(spray_angle_deg, bool):
        return None

    ev = _clamp(ev, 20.0, 125.0)
    launch = _clamp(launch, -30.0, 88.5)
    spray = _clamp(spray, -180.0, 180.0)
    contact_value = _as_float(contact_height_ft)
    contact_height = CONTACT_HEIGHT_FT if contact_value is None else _clamp(contact_value, 0.0, 6.0)

    motion = build_flight_motion_dict(
        ev,
        launch,
        spray,
        contact_height_ft=contact_height,
        backspin_rpm=backspin_rpm,
        sidespin_rpm=sidespin_rpm,
        trajectory=trajectory,
        wall_enabled=wall_enabled,
    )
    traj: BattedBallTrajectory = motion['trajectory']
    td_evt = motion['touchdown_event']
    wall_evt = motion['wall_hit_event']
    rest_evt = motion['rest_event']

    caromed_in_air = (
        wall_evt is not None
        and (td_evt is None or wall_evt.t_s <= td_evt.t_s)
    )
    if launch < GROUND_LAUNCH_ANGLE or caromed_in_air or td_evt is None:
        t_end = float(rest_evt.t_s) if rest_evt is not None else traj.states[-1].t_s
        end_pos = rest_evt.pos if rest_evt is not None else (traj.states[-1].x, traj.states[-1].y, traj.states[-1].z)
    else:
        t_end = float(td_evt.t_s)
        end_pos = td_evt.pos

    if sample_count is None:
        samples = traj.samples_until(t_end)
    else:
        try:
            sc = max(2, min(64, int(sample_count)))
        except (TypeError, ValueError):
            sc = TRACE_SAMPLE_COUNT
        samples = traj.samples_until(t_end, min_samples=sc, max_samples=sc)

    landing_x = round(end_pos[0], 2)
    landing_y = round(end_pos[1], 2)
    distance = round(math.hypot(end_pos[0], end_pos[1]), 1)
    if samples:
        samples[-1] = [landing_x, landing_y, round(max(0.0, end_pos[2]), 2), round(t_end, 3)]

    wire_events = [e.to_wire_dict() for e in traj.events if e.t_s <= t_end + 1e-6]

    return {
        'exit_velocity_mph': round(ev, 1),
        'launch_angle_deg': round(launch, 1),
        'spray_angle_deg': round(spray, 1),
        'hang_time_s': round(t_end, 3),
        'apex_height_ft': motion['apex_height_ft'],
        'distance_ft': distance,
        'landing_x_ft': landing_x,
        'landing_y_ft': landing_y,
        'sample_count': len(samples),
        'samples': samples,
        'events': wire_events,
        'backspin_rpm': motion['backspin_rpm'],
        'sidespin_rpm': motion['sidespin_rpm'],
        'model_version': MODEL_VERSION,
    }


def compute_batted_ball_trace(
    exit_velocity_mph: Any,
    launch_angle_deg: Any,
    spray_angle_deg: Any,
    contact_height_ft: float = CONTACT_HEIGHT_FT,
    sample_count: Optional[int] = None,
    backspin_rpm: Optional[float] = None,
    sidespin_rpm: Optional[float] = None,
    wall_enabled: bool = True,
    trajectory: Optional[BattedBallTrajectory] = None,
) -> Optional[Dict[str, Any]]:
    """API-facing trace payload; respects the trace-telemetry flag."""
    if not BALL_FLIGHT_TRACE_ENABLED:
        return None
    return compute_batted_ball_geometry(
        exit_velocity_mph,
        launch_angle_deg,
        spray_angle_deg,
        contact_height_ft=contact_height_ft,
        sample_count=sample_count,
        backspin_rpm=backspin_rpm,
        sidespin_rpm=sidespin_rpm,
        wall_enabled=wall_enabled,
        trajectory=trajectory,
    )
