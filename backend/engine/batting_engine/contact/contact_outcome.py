"""
Contact-driven batted-ball outcome classification.

The unified `Bat` solver (or legacy client contact report) reports where and how the bat met the ball. This module turns the
resulting exit velocity, launch angle, and spray angle into the same
PitchResultType taxonomy used by the legacy ratings path, but it derives the
result from the actual landing point instead of ratings-based probabilities.

In-play outs come from a fielder-reach model: each fielder has a baseline
range radius around a standard position. A fair ball that lands inside any
fielder's radius is an out; a fair ball outside every radius is a hit. Both
the AI ContactResolver path and the player-contact path use this classifier.

Fielders are in Statcast feet: +X is the right-field/first-base side, +Y is
depth toward center field. The catcher is intentionally excluded so weak
grounders in front of the plate are infield hits rather than automatic outs.
"""

import math
import random
from typing import Any, Dict, Mapping, Optional, Tuple

from ..bat import clamp_spin_rpm
from ...game_engine.fielding_logic import ActiveDefense
from ...game_engine.physics.ball_flight import (
    BALL_FLIGHT_TRACE_ENABLED,
    EVENT_OVER_WALL_HR,
    MODEL_VERSION,
    compute_batted_ball_geometry,
    evaluate_fair_ball_path,
    ground_transit_time,
    is_fair_point,
    solve_ground_motion,
)
from ...game_engine.physics.fielder_intercept import (
    generate_bounded_samples,
    solve_continuous_ball_flight,
    solve_defense_intercept,
)
from ...game_engine.physics.play_resolution import (
    CATCH_TYPES,
    SETTLE_WINDOW_S,
    simulate_play,
)
from ...game_engine.physics.fielder_throw import (
    BASE_COORDINATES,
    RelayThrowResult,
    ThrowResult,
    evaluate_throw_accuracy,
    solve_fielder_throw,
    solve_relay_throw,
)
from ...game_engine.physics.runner_timing import (
    BasePlayResult,
    calculate_base_to_base_time,
    calculate_home_to_first_time,
    resolve_play_at_base,
)


PARK_FENCE_CENTER_FT = 420.0
PARK_FENCE_LINE_FT = 350.0
FOUL_LINE_DEG = 45.0

# Standard defensive positions plus a baseline reach radius. The radius is the
# total ground a fielder can cover to make a play, not just arm's length, so it
# is intentionally larger than the fielder model. Values are in feet and are
# mirrored in frontend/app/src/services/fielders.ts.
FIELDERS: Tuple[Dict[str, Any], ...] = (
    {'id': 'P', 'label': 'P', 'name': 'pitcher', 'x': 0.0, 'y': 60.5, 'responsibility_radius': 26.0, 'ground_radius': 5.5, 'is_infield': True},
    {'id': '1B', 'label': '1B', 'name': 'first base', 'x': 63.3, 'y': 81.0, 'responsibility_radius': 44.0, 'ground_radius': 12.0, 'is_infield': True},
    {'id': '2B', 'label': '2B', 'name': 'second base', 'x': 45.0, 'y': 115.0, 'responsibility_radius': 48.0, 'ground_radius': 14.0, 'is_infield': True},
    {'id': 'SS', 'label': 'SS', 'name': 'shortstop', 'x': -45.0, 'y': 115.0, 'responsibility_radius': 48.0, 'ground_radius': 14.0, 'is_infield': True},
    {'id': '3B', 'label': '3B', 'name': 'third base', 'x': -60.5, 'y': 78.1, 'responsibility_radius': 44.0, 'ground_radius': 12.0, 'is_infield': True},
    {'id': 'LF', 'label': 'LF', 'name': 'left field', 'x': -122.0, 'y': 268.0, 'responsibility_radius': 64.0, 'ground_radius': 0.0, 'is_infield': False},
    {'id': 'CF', 'label': 'CF', 'name': 'center field', 'x': 0.0, 'y': 335.0, 'responsibility_radius': 68.0, 'ground_radius': 0.0, 'is_infield': False},
    {'id': 'RF', 'label': 'RF', 'name': 'right field', 'x': 122.0, 'y': 268.0, 'responsibility_radius': 64.0, 'ground_radius': 0.0, 'is_infield': False},
)


def _finite(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _fence_distance(spray_angle_deg: float) -> float:
    fraction = min(abs(spray_angle_deg), FOUL_LINE_DEG) / FOUL_LINE_DEG
    return PARK_FENCE_CENTER_FT - (PARK_FENCE_CENTER_FT - PARK_FENCE_LINE_FT) * fraction


def _contact_quality(exit_velocity: float, launch_angle: float) -> str:
    if exit_velocity >= 98.0 and 12.0 <= launch_angle <= 34.0:
        return 'BARREL'
    if exit_velocity >= 88.0:
        return 'SOLID'
    return 'WEAK'


def _field_name(spray_angle: float) -> str:
    if spray_angle >= 22.0:
        return 'right field'
    if spray_angle <= -22.0:
        return 'left field'
    return 'center field'


def fielder_for_landing(
    landing_x_ft: float,
    landing_y_ft: float,
) -> Optional[Dict[str, Any]]:
    """Returns the nearest fielder whose reach radius contains the landing."""
    nearest: Optional[Dict[str, Any]] = None
    for fielder in FIELDERS:
        distance = math.hypot(landing_x_ft - fielder['x'], landing_y_ft - fielder['y'])
        if distance <= fielder['responsibility_radius'] and (nearest is None or distance < nearest['distance']):
            nearest = {**fielder, 'distance': distance}
    return nearest


def fielder_for_ground_path(
    spray_deg: float,
    total_distance: float,
) -> Optional[Dict[str, Any]]:
    """Returns the infielder who intercepts the ground ball along its trajectory."""
    phi = math.radians(spray_deg)
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    candidate: Optional[Dict[str, Any]] = None

    for f in FIELDERS:
        if not f.get('is_infield', False):
            continue
        s_closest = f['x'] * sin_phi + f['y'] * cos_phi
        if s_closest < 10.0 or s_closest > total_distance + 5.0:
            continue
        d_perp = abs(f['x'] * cos_phi - f['y'] * sin_phi)
        ground_radius = f.get('ground_radius', f['responsibility_radius'])
        if d_perp <= ground_radius:
            dist = math.hypot(f['x'] - s_closest * sin_phi, f['y'] - s_closest * cos_phi)
            if candidate is None or dist < candidate['distance']:
                candidate = {**f, 'distance': dist, 's_fielded': s_closest}

    return candidate


def _clamp_samples_to_distance(
    samples: list,
    target_dist: float,
    sin_phi: float,
    cos_phi: float,
    target_count: int = 20,
) -> list:
    out = []
    for pt in samples:
        s = math.hypot(pt[0], pt[1])
        if s < target_dist:
            out.append(pt)
        else:
            break
    end_pt = [round(target_dist * sin_phi, 1), round(target_dist * cos_phi, 1), 0.0]
    out.append(end_pt)
    if len(out) < 2 or target_count <= 2:
        return out

    cum_lens = [0.0]
    for i in range(1, len(out)):
        dx = out[i][0] - out[i - 1][0]
        dy = out[i][1] - out[i - 1][1]
        dz = out[i][2] - out[i - 1][2]
        cum_lens.append(cum_lens[-1] + math.sqrt(dx * dx + dy * dy + dz * dz))

    total_len = cum_lens[-1]
    if total_len < 1e-6:
        return [out[0]] * target_count

    resampled = [out[0]]
    cur_idx = 0
    for j in range(1, target_count - 1):
        target_s = j * total_len / (target_count - 1)
        while cur_idx < len(cum_lens) - 2 and cum_lens[cur_idx + 1] < target_s:
            cur_idx += 1
        seg_len = cum_lens[cur_idx + 1] - cum_lens[cur_idx]
        alpha = (target_s - cum_lens[cur_idx]) / seg_len if seg_len > 1e-6 else 0.0
        p0 = out[cur_idx]
        p1 = out[cur_idx + 1]
        resampled.append([
            round(p0[0] + alpha * (p1[0] - p0[0]), 2),
            round(p0[1] + alpha * (p1[1] - p0[1]), 2),
            round(max(0.0, p0[2] + alpha * (p1[2] - p0[2])), 2),
        ])
    resampled.append(end_pt)
    return resampled


def _describe(
    call: str,
    exit_velocity: float,
    launch_angle: float,
    spray_angle: float,
    distance: float,
    fielder: Optional[Dict[str, Any]] = None,
) -> str:
    field = _field_name(spray_angle)
    if call == 'HOME_RUN':
        return f'CRUSHED! Home run to {field} ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'TRIPLE':
        return f'Triple into the gap at {field} ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'DOUBLE':
        return f'Double into the gap at {field} ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'SINGLE':
        if distance < 90.0:
            return f'Infield single ({exit_velocity} MPH, {launch_angle}°).'
        return f'Base hit into {field} ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'FOUL':
        return f'Foul ball into {field} ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'ERROR':
        return f'Reached on error ({exit_velocity} MPH, {launch_angle}°).'
    if call == 'FIELDERS_CHOICE':
        return "Fielder's choice."
    if call == 'DOUBLE_PLAY':
        return 'Double play.'
    if call == 'IN_PLAY_OUT' and fielder is not None:
        label = fielder['label']
        if launch_angle < 8.0:
            return f'Ground out to {label} ({exit_velocity} MPH, {launch_angle}°).'
        if launch_angle > 38.0:
            return f'Pop out to {label} ({exit_velocity} MPH, {launch_angle}°).'
        return f'Fly out to {label} ({exit_velocity} MPH, {launch_angle}°).'
    return f'Out in {field} ({exit_velocity} MPH, {launch_angle}°).'


def derive_fielding_rng(rng: Optional[Any]) -> Optional[Any]:
    """
    Derives an independent deterministic Random instance from a seeded Random's
    internal state without consuming draws from the parent PRNG.
    """
    if rng is None or rng is random or not hasattr(rng, "getstate"):
        return rng
    state = rng.getstate()
    state_words = state[1] if isinstance(state, (tuple, list)) and len(state) > 1 else ()
    seed = 0x9E3779B9
    for i, w in enumerate(state_words):
        seed = (seed * 1315423911 + int(w) + i) & 0xFFFFFFFF
    if isinstance(state, (tuple, list)) and len(state) > 2 and state[2] is not None:
        for b in repr(state[2]).encode("ascii"):
            seed = (seed * 1315423911 + b) & 0xFFFFFFFF
    return random.Random(seed)


def _relay_throw_telemetry(result: RelayThrowResult) -> Dict[str, Any]:
    segment = result.segments[-1]
    return {
        'thrower_id': result.thrower_id,
        'target_base': result.target_base,
        'is_relay': result.is_relay,
        'cutoff_fielder_id': result.cutoff_fielder_id,
        'transfer_time_s': segment.transfer_time_s,
        'throw_flight_time_s': segment.throw_flight_time_s,
        'throw_start_time_s': segment.throw_start_time_s,
        'ball_arrival_time_s': result.ball_arrival_time_s,
        'throw_distance_ft': segment.throw_distance_ft,
        'throw_velocity_mph': segment.throw_velocity_mph,
        'offline_distance_ft': segment.offline_distance_ft,
        'is_unassisted': segment.is_unassisted,
        'is_error': result.is_error,
        'error_type': result.error_type,
        'sample_count': len(segment.samples),
        'samples': segment.samples,
    }


def _simulation_fields(sim: Dict[str, Any]) -> Dict[str, Any]:
    """Builds the additive timeline fields for a batted-ball trace."""
    return {
        'throw': sim.get('legacy_throw'),
        'throws': sim.get('throws') or [],
        'throw_times_s': sim.get('throw_times_s') or {},
        'possession': sim.get('possession'),
        'fielding_roles': sim.get('fielding_roles') or {},
        'play_end_time_s': sim.get('play_end_time_s'),
        'settle_window_s': sim.get('settle_window_s', SETTLE_WINDOW_S),
        'is_clean_hit': bool(sim.get('is_clean_hit')),
        'force_play': bool(sim.get('force_play')),
        'outcome_locked': False,
        'resolution_mode': 'contested',
        'play_simulation': {
            'call': sim.get('call'),
            'runs': sim.get('runs', 0),
            'rbi': sim.get('rbi', 0),
            'outs_recorded': sim.get('outs_recorded', 0),
            'double_play': bool(sim.get('double_play')),
            'fielders_choice': bool(sim.get('fielders_choice')),
            'error': sim.get('error'),
            'error_fielder_id': sim.get('error_fielder_id'),
            'sac_fly': bool(sim.get('sac_fly')),
            'result_override': sim.get('result_override'),
            'description_suffix': sim.get('description_suffix'),
            'runners': [
                {
                    'key': entry.get('key'),
                    'runner_id': entry.get('runner_id'),
                    'name': entry.get('name'),
                    'speed': entry.get('speed'),
                    'role': entry.get('role'),
                    'start_base': entry.get('start_base'),
                    'end_base': entry.get('end_base'),
                    'is_out': bool(entry.get('is_out')),
                    'scored': bool(entry.get('scored')),
                    'safe': bool(entry.get('safe')),
                    'reason': entry.get('reason'),
                    'out_reason': entry.get('out_reason'),
                    'arrival_time_s': entry.get('arrival_time_s'),
                }
                for entry in (sim.get('runners') or [])
                if isinstance(entry, Mapping)
            ],
        },
    }


def resolve_contact_outcome(
    exit_velocity_mph: Any,
    launch_angle_deg: Any,
    spray_angle_deg: Any,
    batter_speed: float = 75.0,
    defense: Optional[ActiveDefense] = None,
    rng: Optional[Any] = None,
    runners: Optional[Tuple[bool, bool, bool]] = None,
    outs: Optional[int] = None,
    batter_runner: Optional[Any] = None,
    base_runners: Optional[Any] = None,
    backspin_rpm: Optional[float] = None,
    sidespin_rpm: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Classify a player-contact batted ball from its actual landing point.

    Returns ``None`` when the inputs are invalid or the trace flag is disabled.
    All batted contact (fair or foul) carries the trace for flight animation and tracking.
    """
    ev = _finite(exit_velocity_mph)
    launch = _finite(launch_angle_deg)
    spray = _finite(spray_angle_deg)
    if ev is None or launch is None or spray is None:
        return None

    clamped_backspin, clamped_sidespin = clamp_spin_rpm(backspin_rpm, sidespin_rpm)
    spin_fields: Dict[str, float] = {}
    if clamped_backspin is not None or clamped_sidespin is not None:
        spin_fields = {
            'backspin_rpm': round(0.0 if clamped_backspin is None else clamped_backspin, 1),
            'sidespin_rpm': round(0.0 if clamped_sidespin is None else clamped_sidespin, 1),
        }

    launch = _clamp(launch, -25.0, 88.5)
    ev = _clamp(ev, 20.0 if launch >= 70.0 else 45.0, 122.0)
    spray = _clamp(spray, -180.0, 180.0)
    effective_speed = batter_speed
    if batter_runner is not None:
        try:
            if isinstance(batter_runner, dict):
                effective_speed = batter_runner.get('speed', batter_speed)
            else:
                effective_speed = getattr(batter_runner, 'speed', batter_speed)
        except Exception:
            effective_speed = batter_speed
    speed = _clamp(_finite(effective_speed) or 75.0, 0.0, 100.0)

    active_defense = defense or ActiveDefense.default()
    motion = solve_continuous_ball_flight(
        ev,
        launch,
        spray,
        backspin_rpm=clamped_backspin,
        sidespin_rpm=clamped_sidespin,
    )
    geometry = compute_batted_ball_geometry(
        ev,
        launch,
        spray,
        backspin_rpm=clamped_backspin,
        sidespin_rpm=clamped_sidespin,
        trajectory=motion['trajectory'],
    )
    if geometry is None:
        return None
    trace = geometry if BALL_FLIGHT_TRACE_ENABLED else None

    distance = float(geometry['distance_ft'])
    fair, _ = evaluate_fair_ball_path(motion['trajectory'])

    if not fair:
        if launch >= 10.0:
            foul_intercept = solve_defense_intercept(motion, spray, active_defense, rng=rng)
            if (
                foul_intercept.fielded
                and foul_intercept.t_intercept <= float(motion["t_hang"]) + 0.05
                and foul_intercept.fielding_type in ("ROUTINE_FLY_CATCH", "RUNNING_CATCH", "SLIDING_CATCH", "WALL_LEAP")
            ):
                foul_sim = simulate_play(
                    ball_flight=motion,
                    intercept=foul_intercept,
                    spray_deg=spray,
                    defense=active_defense,
                    bases=base_runners if isinstance(base_runners, Mapping) else None,
                    runners=runners,
                    batter_runner=batter_runner,
                    batter_speed=speed,
                    outs=int(outs or 0),
                    launch_angle_deg=launch,
                    exit_velocity_mph=ev,
                    is_caught_fly=True,
                )
                foul_out_trace = None
                if trace is not None:
                    foul_out_trace = {
                        'exit_velocity_mph': round(ev, 1),
                        'launch_angle_deg': round(launch, 1),
                        'spray_angle_deg': round(spray, 1),
                        'hang_time_s': round(foul_intercept.t_intercept, 3),
                        'apex_height_ft': geometry.get('apex_height_ft', 3.0),
                        'distance_ft': round(foul_intercept.s_intercept, 1),
                        'landing_x_ft': round(foul_intercept.intercept_x, 1),
                        'landing_y_ft': round(foul_intercept.intercept_y, 1),
                        'sample_count': len(foul_intercept.samples),
                        'samples': foul_intercept.samples,
                        'fielded': True,
                        'fielder_id': foul_intercept.fielder_id,
                        'fielder_name': foul_intercept.fielder_name,
                        'fielding_type': foul_intercept.fielding_type,
                        'fielder_start': [round(foul_intercept.fielder_start[0], 2), round(foul_intercept.fielder_start[1], 2)] if foul_intercept.fielder_start else None,
                        'intercept_point': [
                            round(foul_intercept.intercept_x, 2),
                            round(foul_intercept.intercept_y, 2),
                            round(foul_intercept.intercept_z, 2),
                        ],
                        'chase_speed_fps': foul_intercept.chase_speed_fps,
                        'reaction_delay_s': foul_intercept.reaction_delay_s,
                        'direction_angle_deg': foul_intercept.direction_angle_deg,
                        'model_version': geometry.get('model_version', MODEL_VERSION),
                        'events': [
                            e.to_wire_dict()
                            for e in (motion.get('events') or ())
                            if e.t_s <= foul_intercept.t_intercept + 1e-6
                        ],
                        **spin_fields,
                        **_simulation_fields(foul_sim),
                    }
                return {
                    'call': foul_sim.get('call', 'IN_PLAY_OUT'),
                    'is_in_play': True,
                    'description': f"Foul fly out to {foul_intercept.fielder_id}.",
                    'contact_quality': _contact_quality(ev, launch),
                    'batted_ball': foul_out_trace,
                    'exit_velocity_mph': round(ev, 1),
                    'launch_angle_deg': round(launch, 1),
                    'spray_angle_deg': round(spray, 1),
                    'fielder_name': foul_intercept.fielder_id,
                    'fielder_distance_ft': None,
                    'fielder_radius_ft': None,
                    'fielder_responsibility_radius_ft': None,
                }

        foul_trace = None
        if trace is not None:
            t_stop = max(0.01, float(motion["t_total"]))
            foul_samples = generate_bounded_samples(motion, spray, t_stop)
            end_x, end_y = foul_samples[-1][0], foul_samples[-1][1]
            end_distance = math.hypot(end_x, end_y)
            foul_trace = {
                'exit_velocity_mph': round(ev, 1),
                'launch_angle_deg': round(launch, 1),
                'spray_angle_deg': round(spray, 1),
                'hang_time_s': round(t_stop, 3),
                'apex_height_ft': geometry.get('apex_height_ft', 3.0),
                'distance_ft': round(end_distance, 1),
                'landing_x_ft': round(end_x, 1),
                'landing_y_ft': round(end_y, 1),
                'sample_count': len(foul_samples),
                'samples': foul_samples,
                'fielded': False,
                'fielder_id': None,
                'fielder_name': None,
                'fielding_type': 'FOUL',
                'fielder_start': None,
                'intercept_point': None,
                'chase_speed_fps': None,
                'reaction_delay_s': None,
                'direction_angle_deg': None,
                'throw': None,
                'is_clean_hit': False,
                'model_version': geometry.get('model_version', MODEL_VERSION),
                'events': [
                    e.to_wire_dict()
                    for e in (motion.get('events') or ())
                    if e.t_s <= t_stop + 1e-6
                ],
                **spin_fields,
            }

        return {
            'call': 'FOUL',
            'is_in_play': False,
            'description': _describe('FOUL', ev, launch, spray, distance),
            'contact_quality': _contact_quality(ev, launch),
            'batted_ball': foul_trace,
            'exit_velocity_mph': round(ev, 1),
            'launch_angle_deg': round(launch, 1),
            'spray_angle_deg': round(spray, 1),
            'fielder_name': None,
            'fielder_distance_ft': None,
            'fielder_radius_ft': None,
            'fielder_responsibility_radius_ft': None,
        }

    fence = _fence_distance(spray)
    d_landing = motion["landing_distance_ft"]

    hr_evt = motion.get('hr_event')
    if hr_evt is not None and is_fair_point(hr_evt.pos[0], hr_evt.pos[1]):
        call = 'HOME_RUN'
        hr_trace = None
        if trace is not None:
            hr_samples = generate_bounded_samples(motion, spray, motion['t_hang'])
            wall_x = hr_evt.pos[0]
            wall_y = hr_evt.pos[1]
            td_evt = motion.get('touchdown_event')
            hr_end_x = td_evt.pos[0] if td_evt is not None else d_landing * math.sin(math.radians(spray))
            hr_end_y = td_evt.pos[1] if td_evt is not None else d_landing * math.cos(math.radians(spray))
            chaser = active_defense.nearest_fielder_to(wall_x, wall_y, outfield_only=True, by_eta=True)
            hr_trace = {
                'exit_velocity_mph': round(ev, 1),
                'launch_angle_deg': round(launch, 1),
                'spray_angle_deg': round(spray, 1),
                'hang_time_s': round(motion['t_hang'], 3),
                'apex_height_ft': geometry.get('apex_height_ft', 3.0),
                'distance_ft': round(d_landing, 1),
                'landing_x_ft': round(hr_end_x, 1),
                'landing_y_ft': round(hr_end_y, 1),
                'sample_count': len(hr_samples),
                'samples': hr_samples,
                'fielded': False,
                'fielder_id': chaser.position_id,
                'fielder_name': chaser.player.name,
                'fielding_type': 'HOME_RUN',
                'fielder_start': [round(chaser.x, 2), round(chaser.y, 2)],
                'intercept_point': [round(wall_x, 2), round(wall_y, 2), 0.0],
                'chase_speed_fps': round(chaser.sprint_speed_fps, 2),
                'reaction_delay_s': round(chaser.reaction_delay_s, 4),
                'direction_angle_deg': None,
                'throw': None,
                'is_clean_hit': True,
                'model_version': geometry.get('model_version', MODEL_VERSION),
                'events': [
                    e.to_wire_dict()
                    for e in (motion.get('events') or ())
                    if e.t_s <= float(motion['t_hang']) + 1e-6
                ],
                **spin_fields,
            }
        return {
            'call': 'HOME_RUN',
            'is_in_play': True,
            'description': _describe('HOME_RUN', ev, launch, spray, d_landing),
            'contact_quality': _contact_quality(ev, launch),
            'batted_ball': hr_trace,
            'exit_velocity_mph': round(ev, 1),
            'launch_angle_deg': round(launch, 1),
            'spray_angle_deg': round(spray, 1),
            'fielder_name': None,
            'fielder_distance_ft': None,
            'fielder_radius_ft': None,
            'fielder_responsibility_radius_ft': None,
        }

    # 2. In-play defensive pursuit, throw race, and possession settlement
    intercept = solve_defense_intercept(motion, spray, active_defense, rng=rng)

    is_airborne_catch = (
        launch >= 10.0
        and intercept.fielded
        and intercept.t_intercept <= motion['t_hang'] + 0.05
        and intercept.fielding_type in CATCH_TYPES
    )

    sim = simulate_play(
        ball_flight=motion,
        intercept=intercept,
        spray_deg=spray,
        defense=active_defense,
        bases=base_runners if isinstance(base_runners, Mapping) else None,
        runners=runners,
        batter_runner=batter_runner,
        batter_speed=speed,
        outs=int(outs or 0),
        launch_angle_deg=launch,
        exit_velocity_mph=ev,
        is_caught_fly=is_airborne_catch,
    )

    call = str(sim.get('call') or 'SINGLE')
    custom_description = None
    is_clean_hit = bool(sim.get('is_clean_hit'))
    force_play = bool(sim.get('force_play'))
    outcome_locked = False
    resolution_mode = 'contested'
    if call == 'ERROR':
        error_fielder = sim.get('error_fielder_id') or intercept.fielder_id
        custom_description = f"Reached on throwing error by {error_fielder}."
    elif call == 'DOUBLE_PLAY':
        custom_description = "Double play."
    elif call == 'FIELDERS_CHOICE':
        custom_description = "Fielder's choice."
    elif (
        call == 'SINGLE'
        and launch < 10.0
        and intercept.fielded
        and intercept.s_intercept <= 165.0
        and str(intercept.fielder_id or '').upper() in ('P', 'C', '1B', '2B', '3B', 'SS')
    ):
        custom_description = (
            f"Infield single to {intercept.fielder_id}. "
            f"Batter beats the throw ({ev:.1f} MPH, {launch:.1f}°)."
        )

    # Populate backward-compatible fielder info
    fielder_dict = None
    if call == 'IN_PLAY_OUT' and intercept.fielded:
        dist_ran = math.hypot(
            intercept.intercept_x - intercept.fielder_start[0],
            intercept.intercept_y - intercept.fielder_start[1],
        ) if intercept.fielder_start else 0.0
        fielder_dict = {
            'id': intercept.fielder_id,
            'label': intercept.fielder_id,
            'distance': round(dist_ran, 1),
            'radius': max(26.0, round(dist_ran + 5.0, 1)),
            'responsibility_radius': max(26.0, round(dist_ran + 5.0, 1)),
        }

    batted_ball_trace = None
    if trace is not None:
        if launch < 10.0 or call == 'IN_PLAY_OUT':
            landing_pt_x = round(intercept.intercept_x, 1)
            landing_pt_y = round(intercept.intercept_y, 1)
        else:
            landing_pt_x = round(d_landing * math.sin(math.radians(spray)), 1)
            landing_pt_y = round(d_landing * math.cos(math.radians(spray)), 1)

        batted_ball_trace = {
            'exit_velocity_mph': round(ev, 1),
            'launch_angle_deg': round(launch, 1),
            'spray_angle_deg': round(spray, 1),
            'hang_time_s': round(intercept.t_intercept, 3),
            'apex_height_ft': geometry.get('apex_height_ft', 3.0),
            'distance_ft': round(intercept.s_intercept, 1),
            'landing_x_ft': landing_pt_x,
            'landing_y_ft': landing_pt_y,
            'sample_count': len(intercept.samples),
            'samples': intercept.samples,
            'fielded': intercept.fielded,
            'fielder_id': intercept.fielder_id,
            'fielder_name': intercept.fielder_name,
            'fielding_type': intercept.fielding_type,
            'fielder_start': [round(intercept.fielder_start[0], 2), round(intercept.fielder_start[1], 2)] if intercept.fielder_start else None,
            'intercept_point': [
                round(intercept.intercept_x, 2),
                round(intercept.intercept_y, 2),
                round(intercept.intercept_z, 2),
            ],
            'chase_speed_fps': intercept.chase_speed_fps,
            'reaction_delay_s': intercept.reaction_delay_s,
            'direction_angle_deg': intercept.direction_angle_deg,
            **{
                key: value
                for key, value in _simulation_fields(sim).items()
                if key not in ('is_clean_hit', 'force_play', 'outcome_locked', 'resolution_mode')
            },
            'is_clean_hit': is_clean_hit,
            'force_play': force_play,
            'outcome_locked': outcome_locked,
            'resolution_mode': resolution_mode,
            'model_version': geometry.get('model_version', MODEL_VERSION),
            'events': [
                e.to_wire_dict()
                for e in (intercept.events if getattr(intercept, 'events', None) else (motion.get('events') or ()))
                if e.t_s <= intercept.t_intercept + 1e-6
            ],
            **spin_fields,
        }

    final_description = custom_description if custom_description is not None else _describe(
        call, ev, launch, spray, intercept.s_intercept, fielder_dict
    )

    return {
        'call': call,
        'is_in_play': True,
        'description': final_description,
        'contact_quality': _contact_quality(ev, launch),
        'batted_ball': batted_ball_trace,
        'exit_velocity_mph': round(ev, 1),
        'launch_angle_deg': round(launch, 1),
        'spray_angle_deg': round(spray, 1),
        'fielder_name': fielder_dict['label'] if fielder_dict is not None else None,
        'fielder_distance_ft': fielder_dict['distance'] if fielder_dict is not None else None,
        'fielder_radius_ft': fielder_dict['radius'] if fielder_dict is not None else None,
        'fielder_responsibility_radius_ft': fielder_dict['responsibility_radius'] if fielder_dict is not None else None,
    }
