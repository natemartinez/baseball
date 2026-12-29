"""
Deterministic post-intercept batted-ball play resolution.

After the batted ball is intercepted, this module simulates:

    fielder throw(s) to an eligible infielder (3B, SS, 2B, 1B, C, P)
    + baserunner advancement
    + ball-vs-runner races at bases
    + infielder possession and the 2.5s no-movement settle window

The simulation is deterministic and consumes no RNG draws. It reuses the
existing throw kinematics (`fielder_throw.py`), runner timing helpers
(`runner_timing.py`), and baserunning judgment gates
(`baserunning_decisions.py`).

The result is a plain dictionary suitable for inclusion in the
`batted_ball` telemetry payload.
"""

from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from backend.engine.models.baserunner import Baserunner, coerce_bases, coerce_runner
from backend.engine.game_engine.physics.fielder_throw import (
    BASE_COORDINATES,
    evaluate_throw_accuracy,
    solve_fielder_throw,
)
from backend.engine.game_engine.physics.runner_timing import (
    calculate_base_to_base_time,
    calculate_home_to_first_time,
    calculate_tag_up_time,
)
from backend.engine.game_engine.game_logic.baserunning_decisions import (
    judgment_attempt,
    runner_speed,
)
from backend.engine.game_engine.fielding_logic import FielderState
from backend.engine.models.player import Player

SETTLE_WINDOW_S = 2.5
NO_RUNNER_SETTLE_WINDOW_S = 0.5
RELAY_THRESHOLD_FT = 165.0
CUTOFF_ETA_LEAD_S = 0.10
MAX_CUTOFF_HOLD_S = 1.2
ERROR_RECOVERY_S = 0.4
MAX_PLAY_TIME_S = 60.0
MAX_THROWS = 24
MAX_STEPS = 2000
EXTRA_BASE_SAFETY_S = 0.7
TAG_UP_SAFETY_S = 0.4
MIN_EXTRA_BASE_SPEED = 55.0

ELIGIBLE_RECEIVERS = ('3B', 'SS', '2B', '1B', 'C', 'P')
ELIGIBLE_RECEIVER_SET = frozenset(ELIGIBLE_RECEIVERS)
INFIELD_FIELDERS = frozenset({'P', 'C', '1B', '2B', '3B', 'SS'})
OUTFIELD_FIELDERS = frozenset({'LF', 'CF', 'RF'})
CATCH_TYPES = ('ROUTINE_FLY_CATCH', 'RUNNING_CATCH', 'SLIDING_CATCH', 'WALL_LEAP')

BASE_CODES = ('HOME', '1B', '2B', '3B')
BASE_INDEX = {'HOME': 0, '1B': 1, '2B': 2, '3B': 3}
NEXT_BASE = {'HOME': '1B', '1B': '2B', '2B': '3B', '3B': 'HOME'}
BASE_FIELD = {'1B': 'first', '2B': 'second', '3B': 'third'}
FIELD_BASE = {'first': '1B', 'second': '2B', 'third': '3B'}


@dataclass
class _RunnerState:
    key: str
    runner_id: Any
    name: str
    speed: float
    role: str
    start_base: str
    current_base: str
    traits: Tuple[str, ...] = ()
    status: str = 'HOLD'
    target_base: Optional[str] = None
    arrival_time: Optional[float] = None
    leg_start_time: Optional[float] = None
    leg_reason: str = 'held'
    leg_is_force: bool = False
    leg_is_tag: bool = False
    is_out: bool = False
    out_base: Optional[str] = None
    out_reason: Optional[str] = None
    out_time: Optional[float] = None
    scored_at: Optional[float] = None
    scored_step_reason: Optional[str] = None
    scored: bool = False
    end_base: Optional[str] = None
    final_reason: Optional[str] = 'held'
    error_protected_base: Optional[str] = None


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(number):
        return float(default)
    return number


def _clamp_speed(value: Any, default: float = 65.0) -> float:
    return max(0.0, min(100.0, _finite(value, default)))


def _base_coords(base: str) -> Tuple[float, float, float]:
    key = str(base or '1B').upper()
    if key in BASE_COORDINATES:
        return (
            float(BASE_COORDINATES[key][0]),
            float(BASE_COORDINATES[key][1]),
            float(BASE_COORDINATES[key][2]),
        )
    return (
        float(BASE_COORDINATES['1B'][0]),
        float(BASE_COORDINATES['1B'][1]),
        float(BASE_COORDINATES['1B'][2]),
    )


def _fielder_state(defense: Any, position_id: str) -> FielderState:
    pos = str(position_id or '').upper()
    if defense is not None:
        getter = getattr(defense, 'get_fielder', None)
        if callable(getter):
            try:
                state = getter(pos)
            except Exception:
                state = None
            if state is not None:
                return state
    if pos == 'C':
        player = Player(
            name='Catcher',
            position='C',
            ratings={'speed': 45.0, 'fielding': 75.0, 'range': 60.0, 'reaction': 75.0},
        )
        return FielderState(player=player, position_id='C', x=0.0, y=-2.5, depth_ft=2.5)
    base_x, base_y, _ = _base_coords(pos if pos in BASE_CODES else '1B')
    if pos == 'P':
        base_x, base_y = 0.0, 60.5
    player = Player(
        name='Default ' + (pos or 'F'),
        position=pos or 'DH',
        ratings={'speed': 65.0, 'fielding': 65.0},
    )
    return FielderState(
        player=player,
        position_id=pos or 'CF',
        x=float(base_x),
        y=float(base_y),
        depth_ft=round(math.hypot(base_x, base_y), 1),
    )


def _base_receiver_id(
    base: str,
    holder_xy: Tuple[float, float],
    defense: Any,
    exclude_id: Optional[str] = None,
) -> str:
    code = str(base or '1B').upper()
    excluded = str(exclude_id or '').upper() if exclude_id is not None else ''
    if code == '1B':
        return 'P' if excluded == '1B' else '1B'
    if code == '3B':
        for candidate in ('3B', 'SS', 'P'):
            if candidate != excluded:
                return candidate
        return '3B'
    if code == '2B':
        best = '2B'
        best_dist: Optional[float] = None
        candidates = ('2B', 'SS')
        filtered = [c for c in candidates if c != excluded] or list(candidates)
        for candidate in filtered:
            state = _fielder_state(defense, candidate)
            dist = math.hypot(state.x - holder_xy[0], state.y - holder_xy[1])
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best = candidate
        return best
    if code == 'HOME':
        for candidate in ('C', 'P'):
            if candidate != excluded:
                return candidate
        return 'C'
    return '1B'


def _receiver_target(
    base: str,
    holder_xy: Tuple[float, float],
    defense: Any,
    exclude_id: Optional[str] = None,
) -> Tuple[str, str, Tuple[float, float, float]]:
    code = str(base or '1B').upper()
    receiver = _base_receiver_id(code, holder_xy, defense, exclude_id=exclude_id)
    if code in BASE_CODES:
        return receiver, code, _base_coords(code)
    return receiver, '1B', _base_coords('1B')


def _receiver_arrival_eta_s(state: FielderState, target_xy: Tuple[float, float]) -> float:
    """Estimates receiver arrival time (s) to target_xy using exponential sprint ramp."""
    dx = float(target_xy[0]) - float(state.x)
    dy = float(target_xy[1]) - float(state.y)
    dist = math.hypot(dx, dy)
    reaction_s = max(0.0, float(state.reaction_delay_s)) + 0.06
    if dist <= 1e-3:
        return round(reaction_s, 3)
    v_cap = max(1e-3, float(state.sprint_speed_fps) * 0.90)
    tau = 0.60
    lo = dist / v_cap
    hi = lo + tau
    for _ in range(16):
        mid = 0.5 * (lo + hi)
        d_mid = v_cap * (mid - tau * (1.0 - math.exp(-mid / tau)))
        if d_mid < dist:
            lo = mid
        else:
            hi = mid
    return round(reaction_s + 0.5 * (lo + hi), 3)


def _cutoff_receiver(
    holder_xy: Tuple[float, float],
    target_base: str,
    defense: Any,
) -> Optional[Tuple[str, str, Tuple[float, float, float]]]:
    target_code = str(target_base or 'HOME').upper()
    if target_code not in BASE_CODES:
        target_code = '2B'
    target_x, target_y, _ = _base_coords(target_code)
    hx = float(holder_xy[0])
    hy = float(holder_xy[1])
    dx = hx - target_x
    dy = hy - target_y
    dist_total = math.hypot(dx, dy)
    if dist_total < 1e-6:
        return None
    if target_code == 'HOME':
        cutoff_id = 'SS' if hx <= 25.0 else '1B'
    else:
        cutoff_id = 'SS' if hx <= 0.0 else '2B'
    dist_from_target = min(dist_total * 0.55, 120.0 if target_code == 'HOME' else 85.0)
    ux = dx / dist_total
    uy = dy / dist_total
    cx = max(-180.0, min(180.0, target_x + ux * dist_from_target))
    cy = max(20.0, min(260.0, target_y + uy * dist_from_target))
    return cutoff_id, target_code, (cx, cy, 5.0)


def _return_target_plan(
    holder_xy: Tuple[float, float],
    defense: Any,
) -> Tuple[str, str, Tuple[float, float, float], bool]:
    candidates: List[Tuple[float, str, str, Tuple[float, float, float]]] = []
    for base in ('1B', '2B', '3B', 'HOME'):
        receiver, base_code, coords = _receiver_target(base, holder_xy, defense)
        dist = math.hypot(coords[0] - holder_xy[0], coords[1] - holder_xy[1])
        candidates.append((dist, receiver, base_code, coords))
    p_state = _fielder_state(defense, 'P')
    p_coords = (float(p_state.x), float(p_state.y), 5.0)
    candidates.append(
        (
            math.hypot(p_coords[0] - holder_xy[0], p_coords[1] - holder_xy[1]),
            'P',
            'P',
            p_coords,
        )
    )
    candidates.sort(key=lambda item: (item[0], item[2]))
    dist, receiver, base_code, coords = candidates[0]
    if dist > RELAY_THRESHOLD_FT:
        cutoff_base = base_code if base_code in BASE_CODES else '2B'
        cutoff = _cutoff_receiver(holder_xy, cutoff_base, defense)
        if cutoff is not None:
            return cutoff[0], cutoff[1], cutoff[2], True
    return receiver, base_code, coords, False


def _choose_return_target(
    holder_xy: Tuple[float, float],
    defense: Any,
) -> Tuple[str, str, Tuple[float, float, float]]:
    receiver, base_code, coords, _ = _return_target_plan(holder_xy, defense)
    return receiver, base_code, coords


def _build_segment(
    thrower_id: str,
    start_xyz: Tuple[float, float, float],
    base_time: float,
    receiver_id: str,
    target_base: str,
    target_coords: Tuple[float, float, float],
    defense: Any,
    fielding_type: str,
    *,
    is_cutoff: bool = False,
    out_attempt: bool = False,
    intended_base: Optional[str] = None,
) -> Dict[str, Any]:
    thrower_state = _fielder_state(defense, thrower_id)
    thrower_player = getattr(thrower_state, 'player', None)
    tx, ty, tz = target_coords
    resolved_target_base = target_base if str(target_base).upper() in BASE_COORDINATES else '1B'
    effective_base_time = float(base_time)
    raw = solve_fielder_throw(
        thrower_id,
        float(start_xyz[0]),
        float(start_xyz[1]),
        float(start_xyz[2]),
        effective_base_time,
        fielding_type=fielding_type or 'GROUND_SCOOP',
        fielder=thrower_player,
        target_base=resolved_target_base,
        target_coords=(float(tx), float(ty), float(tz)),
    )
    if is_cutoff:
        receiver_state = _fielder_state(defense, receiver_id)
        receiver_eta = _receiver_arrival_eta_s(receiver_state, (float(tx), float(ty)))
        target_arrival = receiver_eta - CUTOFF_ETA_LEAD_S
        if float(raw.ball_arrival_time_s) < target_arrival:
            shift = min(MAX_CUTOFF_HOLD_S, target_arrival - float(raw.ball_arrival_time_s))
            if shift > 1e-3:
                effective_base_time += shift
                raw = solve_fielder_throw(
                    thrower_id,
                    float(start_xyz[0]),
                    float(start_xyz[1]),
                    float(start_xyz[2]),
                    effective_base_time,
                    fielding_type=fielding_type or 'GROUND_SCOOP',
                    fielder=thrower_player,
                    target_base=resolved_target_base,
                    target_coords=(float(tx), float(ty), float(tz)),
                )
    evaluated = evaluate_throw_accuracy(
        raw,
        receiver_catch_radius_ft=6.0,
        rng=None,
        error_probability=0.0,
    )
    samples = [
        [
            round(float(sample[0]), 2),
            round(float(sample[1]), 2),
            round(float(sample[2]), 2),
            round(float(sample[3]), 3),
        ]
        for sample in (evaluated.samples or [])
        if isinstance(sample, (list, tuple)) and len(sample) >= 4
    ]
    if len(samples) > 3:
        sample_indices = [0, len(samples) // 2, len(samples) - 1]
        samples = [samples[index] for index in sample_indices]
    return {
        'thrower_id': str(evaluated.thrower_id or thrower_id).upper(),
        'receiver_id': str(receiver_id or '').upper(),
        'target_base': str(target_base or '1B').upper(),
        'target_point': [round(float(tx), 1), round(float(ty), 1), round(float(tz), 1)],
        'throw_start_time_s': round(float(evaluated.throw_start_time_s), 3),
        'ball_arrival_time_s': round(float(evaluated.ball_arrival_time_s), 3),
        'is_error': bool(evaluated.is_error),
        'error_type': evaluated.error_type,
        'samples': samples,
        'is_cutoff': bool(is_cutoff),
        'is_unassisted': bool(evaluated.is_unassisted),
        'out_attempt': bool(out_attempt),
    }


def _estimate_runner_specs(
    bases: Optional[Mapping[str, Any]],
    runners: Optional[Sequence[bool]],
    batter_runner: Any,
    batter_speed: float,
) -> Tuple[Dict[str, Optional[Baserunner]], Baserunner]:
    if isinstance(bases, Mapping):
        normalized = coerce_bases(bases)
    else:
        normalized = {'first': None, 'second': None, 'third': None}
        if runners is not None:
            flags = list(runners) + [False, False, False]
            for index, field_name in enumerate(('first', 'second', 'third')):
                if bool(flags[index]):
                    normalized[field_name] = Baserunner.from_dict(
                        {
                            'id': 'runner-' + field_name,
                            'name': 'Runner on ' + field_name,
                            'speed': 65.0,
                        }
                    )
    batter = coerce_runner(batter_runner)
    if batter is None:
        batter = Baserunner.from_dict(
            {
                'id': 'batter',
                'name': 'Batter',
                'speed': _clamp_speed(batter_speed, 75.0),
            }
        )
    return normalized, batter


class _PlaySimulator:
    def __init__(
        self,
        *,
        ball_flight: Mapping[str, Any],
        intercept: Any,
        defense: Any,
        bases: Optional[Mapping[str, Any]],
        runners: Optional[Sequence[bool]],
        batter_runner: Any,
        batter_speed: float,
        outs: int,
        inning: int,
        score_diff: int,
        launch_angle_deg: float,
        exit_velocity_mph: float,
        is_caught_fly: Optional[bool],
        batting_aggression: float,
    ) -> None:
        self.defense = defense
        self.launch = _finite(launch_angle_deg)
        self.ev = _finite(exit_velocity_mph, 90.0)
        self.outs_before = max(0, int(outs or 0))
        self.inning = int(inning or 1)
        self.score_diff = int(score_diff or 0)
        self.batting_aggression = max(0.5, min(1.5, _finite(batting_aggression, 1.0)))

        self.fielded = bool(getattr(intercept, 'fielded', False))
        self.fielding_type = str(
            getattr(intercept, 'fielding_type', 'GROUND_SCOOP') or 'GROUND_SCOOP'
        ).upper()
        self.intercept_fielder_id = str(getattr(intercept, 'fielder_id', '') or '').upper()
        self.intercept_s = _finite(getattr(intercept, 's_intercept', 0.0), 0.0)
        self.t_intercept = round(_finite(getattr(intercept, 't_intercept', 0.0), 0.0), 3)
        self.intercept_point = (
            _finite(getattr(intercept, 'intercept_x', 0.0), 0.0),
            _finite(getattr(intercept, 'intercept_y', 0.0), 0.0),
            _finite(getattr(intercept, 'intercept_z', 0.0), 0.0),
        )
        self.t_hang = (
            _finite(ball_flight.get('t_hang', 0.0), 0.0)
            if isinstance(ball_flight, Mapping)
            else 0.0
        )

        if is_caught_fly is None:
            self.is_caught_fly = (
                self.launch >= 10.0
                and self.fielded
                and self.t_intercept <= self.t_hang + 0.05
                and self.fielding_type in CATCH_TYPES
            )
        else:
            self.is_caught_fly = bool(is_caught_fly)

        self.infield_grounder = (
            self.launch < 10.0
            and self.fielded
            and self.intercept_fielder_id in INFIELD_FIELDERS
            and self.intercept_s <= 165.0
        )

        bases_map, batter_obj = _estimate_runner_specs(
            bases, runners, batter_runner, batter_speed
        )
        self.first_occupied = bases_map.get('first') is not None
        self.targeted_bases: set[str] = set()

        self.runners: List[_RunnerState] = []
        for field_name, start_base in (('third', '3B'), ('second', '2B'), ('first', '1B')):
            runner_obj = bases_map.get(field_name)
            if runner_obj is None:
                continue
            runner_id = runner_obj.id if runner_obj.id is not None else 'x'
            self.runners.append(
                _RunnerState(
                    key='base-' + field_name + '-' + str(runner_id),
                    runner_id=runner_obj.id,
                    name=runner_obj.name,
                    speed=runner_speed(runner_obj),
                    role='BASE_RUNNER',
                    start_base=start_base,
                    current_base=start_base,
                    traits=tuple(runner_obj.traits or ()),
                    end_base=start_base,
                    final_reason='held',
                )
            )

        if batter_runner is not None:
            batter_speed_value = _clamp_speed(
                getattr(batter_runner, 'speed', None),
                _clamp_speed(batter_speed, 75.0),
            )
        else:
            batter_speed_value = _clamp_speed(batter_speed, 75.0)
        is_left_handed = str(
            getattr(batter_obj, 'bats', '') or getattr(batter_obj, 'handedness', '') or ''
        ).upper().startswith('L')
        self.batter_is_left_handed = is_left_handed
        self.batter = _RunnerState(
            key='batter',
            runner_id=batter_obj.id,
            name=batter_obj.name,
            speed=batter_speed_value,
            role='BATTER_RUNNER',
            start_base='HOME',
            current_base='HOME',
            traits=tuple(batter_obj.traits or ()),
            end_base='HOME',
            final_reason='hit_advance',
        )
        self.runners.append(self.batter)

        self.heap: List[Tuple[float, int, int, str, Any]] = []
        self._seq = 0
        self.possession: Optional[Dict[str, Any]] = None
        self.pending_throw: Optional[Dict[str, Any]] = None
        self.initial_holder: Dict[str, Any] = {}
        self.throws: List[Dict[str, Any]] = []
        self.throw_times_s: Dict[str, float] = {}
        self.outs_recorded = 0
        self.scores: List[Dict[str, Any]] = []
        self.had_error = False
        self.error_type: Optional[str] = None
        self.error_fielder_id: Optional[str] = None
        self.last_motion_time = 0.0
        self.current_time = 0.0
        self.play_end_time: Optional[float] = None
        self.settle_start_time: Optional[float] = None
        self.settle_window_used: Optional[float] = None
        self.third_out_time: Optional[float] = None
        self.third_out_force = False
        self.finished = False
        self._tags_processed = False

    def _push(self, time_s: float, priority: int, kind: str, payload: Any) -> None:
        self._seq += 1
        heapq.heappush(
            self.heap,
            (round(max(0.0, float(time_s)), 3), int(priority), self._seq, kind, payload),
        )

    def _schedule_leg(
        self,
        runner: _RunnerState,
        target_base: str,
        *,
        start_time: float,
        duration: float,
        reason: str,
        is_force: bool = False,
        is_tag: bool = False,
    ) -> None:
        runner.status = 'RUNNING'
        runner.target_base = target_base
        if target_base in BASE_CODES:
            self.targeted_bases.add(target_base)
        runner.leg_start_time = round(max(0.0, float(start_time)), 3)
        runner.arrival_time = round(
            max(0.0, float(start_time) + max(0.05, float(duration))), 3
        )
        runner.leg_reason = reason
        runner.leg_is_force = bool(is_force)
        runner.leg_is_tag = bool(is_tag)
        self._push(runner.arrival_time, 1, 'runner_arrive', runner)

    def _attach_runner_meta(self, seg: Dict[str, Any], runner: _RunnerState) -> None:
        runner_arrival = float(runner.arrival_time or 0.0)
        seg['runner_id'] = runner.runner_id
        seg['runner_arrival_time_s'] = round(runner_arrival, 3)
        seg['margin_s'] = round(float(seg['ball_arrival_time_s']) - runner_arrival, 3)
        seg['is_out'] = bool(
            (not seg.get('is_error'))
            and float(seg['ball_arrival_time_s']) <= runner_arrival + 1e-9
        )
        seg['is_close_play'] = abs(float(seg['margin_s'])) <= 0.15
        seg['_target_runner_key'] = runner.key

    def _plan_throw_to_base(
        self,
        holder: Mapping[str, Any],
        target_base: str,
        base_time: float,
        *,
        out_attempt: bool,
        runner: Optional[_RunnerState] = None,
    ) -> Tuple[Dict[str, Any], float]:
        base_code = str(target_base or '1B').upper()
        holder_xy = (float(holder.get('x', 0.0)), float(holder.get('y', 0.0)))
        holder_xyz = (
            float(holder.get('x', 0.0)),
            float(holder.get('y', 0.0)),
            float(holder.get('z', 0.0)),
        )
        thrower_id = str(holder.get('fielder_id') or '').upper()
        base_coords = _base_coords(base_code)
        dist = math.hypot(base_coords[0] - holder_xy[0], base_coords[1] - holder_xy[1])
        if thrower_id == '1B' and base_code == '1B' and dist <= 12.0:
            receiver_id, receiver_base, target_coords = '1B', '1B', base_coords
        elif base_code == '1B' and self.intercept_fielder_id == '1B':
            receiver_id, receiver_base, target_coords = 'P', '1B', base_coords
        else:
            receiver_id, receiver_base, target_coords = _receiver_target(
                base_code, holder_xy, self.defense, exclude_id=thrower_id
            )
            target_x, target_y, _ = target_coords
            dist = math.hypot(target_x - holder_xy[0], target_y - holder_xy[1])

        if thrower_id not in ELIGIBLE_RECEIVER_SET and dist > RELAY_THRESHOLD_FT:
            cutoff = _cutoff_receiver(holder_xy, base_code, self.defense)
            if cutoff is not None:
                cutoff_id, cutoff_base, cutoff_coords = cutoff
                seg1 = _build_segment(
                    thrower_id,
                    holder_xyz,
                    base_time,
                    cutoff_id,
                    cutoff_base,
                    cutoff_coords,
                    self.defense,
                    self.fielding_type,
                    is_cutoff=True,
                    out_attempt=False,
                    intended_base=base_code,
                )
                cutoff_xy = (float(cutoff_coords[0]), float(cutoff_coords[1]))
                second_receiver, _, second_coords = _receiver_target(
                    base_code, cutoff_xy, self.defense, exclude_id=cutoff_id
                )
                seg2 = _build_segment(
                    cutoff_id,
                    (cutoff_coords[0], cutoff_coords[1], 5.0),
                    seg1['ball_arrival_time_s'],
                    second_receiver,
                    base_code,
                    second_coords,
                    self.defense,
                    self.fielding_type,
                    is_cutoff=False,
                    out_attempt=True,
                    intended_base=base_code,
                )
                total = (
                    seg2['ball_arrival_time_s']
                    if not (seg1['is_error'] or seg2['is_error'])
                    else max(seg1['ball_arrival_time_s'], seg2['ball_arrival_time_s'])
                )
                return seg1, float(total)

        seg = _build_segment(
            thrower_id,
            holder_xyz,
            base_time,
            receiver_id,
            receiver_base,
            target_coords,
            self.defense,
            self.fielding_type,
            is_cutoff=False,
            out_attempt=out_attempt,
            intended_base=base_code,
        )
        if out_attempt and runner is not None:
            self._attach_runner_meta(seg, runner)
        return seg, float(seg['ball_arrival_time_s'])

    def _estimate_holder(self, now: float) -> Tuple[Dict[str, Any], float]:
        if self.possession is not None:
            return self.possession, max(float(now), float(self.possession.get('time', now)))
        if self.pending_throw is not None:
            pending = self.pending_throw
            point = pending.get('target_point') or [0.0, 0.0, 0.0]
            return (
                {
                    'fielder_id': pending.get('receiver_id'),
                    'x': float(point[0]),
                    'y': float(point[1]),
                    'z': float(point[2]),
                    'time': float(pending.get('ball_arrival_time_s', now)),
                },
                max(float(now), float(pending.get('ball_arrival_time_s', now))),
            )
        return self.initial_holder, max(float(now), float(self.initial_holder.get('time', 0.0)))

    def _estimate_defense_arrival(self, target_base: str, now: float) -> float:
        holder, base_time = self._estimate_holder(now)
        _, total = self._plan_throw_to_base(
            holder,
            target_base,
            base_time,
            out_attempt=True,
            runner=None,
        )
        return float(total)

    def _schedule_throw(
        self,
        seg: Dict[str, Any],
        now: float,
        *,
        target_runner: Optional[_RunnerState] = None,
    ) -> bool:
        if self.pending_throw is not None or len(self.throws) >= MAX_THROWS:
            return False
        seg = dict(seg)
        if target_runner is not None:
            seg['_target_runner_key'] = target_runner.key
            seg['out_attempt'] = True
        seg['_scheduled_at'] = round(float(now), 3)
        self.throws.append(seg)
        target_base = str(seg.get('target_base') or '').upper()
        if target_base in BASE_CODES and not seg.get('is_error') and not seg.get('is_cutoff'):
            arr = round(float(seg.get('ball_arrival_time_s', 0.0)), 3)
            existing = self.throw_times_s.get(target_base)
            if existing is None or arr < existing:
                self.throw_times_s[target_base] = arr
        self.pending_throw = seg
        self.possession = None
        self._push(float(seg['ball_arrival_time_s']), 0, 'throw_arrive', seg)
        return True

    def _mark_out(self, runner: _RunnerState, t: float, seg: Optional[Dict[str, Any]] = None) -> None:
        if runner.status == 'OUT':
            return
        runner.status = 'OUT'
        runner.is_out = True
        runner.out_time = round(float(t), 3)
        runner.out_base = runner.target_base
        if runner.role == 'BATTER_RUNNER':
            runner.out_reason = 'batter_out'
        elif runner.leg_is_tag:
            runner.out_reason = 'tag_up_out'
        elif runner.leg_is_force:
            runner.out_reason = 'force_out'
        else:
            runner.out_reason = 'out_attempting_extra'
        runner.end_base = runner.out_base
        runner.final_reason = runner.out_reason
        self.outs_recorded += 1
        self.last_motion_time = max(self.last_motion_time, runner.out_time)
        if seg is not None:
            seg['is_out'] = True
            if runner.arrival_time is not None:
                seg['runner_arrival_time_s'] = round(float(runner.arrival_time), 3)
                seg['margin_s'] = round(float(seg['ball_arrival_time_s']) - float(runner.arrival_time), 3)
                seg['is_close_play'] = abs(float(seg['margin_s'])) <= 0.15
        if self.outs_before + self.outs_recorded >= 3:
            self.third_out_time = runner.out_time
            self.third_out_force = runner.out_reason in ('batter_out', 'force_out')

    def _target_free(self, runner: _RunnerState, target_base: str) -> bool:
        for other in self.runners:
            if other is runner:
                continue
            if other.status in ('OUT', 'SCORED'):
                continue
            if other.status == 'HOLD' and other.current_base == target_base:
                return False
            if other.status == 'RUNNING' and other.target_base == target_base:
                return False
        return True

    def _should_attempt_next(self, runner: _RunnerState, target_base: Optional[str], now: float) -> bool:
        if not target_base or target_base not in BASE_CODES:
            return False
        if not self._target_free(runner, target_base):
            return False
        leg_time = calculate_base_to_base_time(speed_rating=runner.speed, distance_ft=90.0) * 0.85
        runner_arrival = now + max(0.1, leg_time)
        ball_arrival = self._estimate_defense_arrival(target_base, now)
        margin = float(ball_arrival) - runner_arrival - EXTRA_BASE_SAFETY_S
        if runner.speed < MIN_EXTRA_BASE_SPEED:
            return False
        eligibility_speed = runner.speed if runner.speed >= 66.0 else 66.0
        attempt, _ = judgment_attempt(
            margin,
            speed=eligibility_speed,
            batting_aggression=self.batting_aggression,
            traits=runner.traits,
            outs=self.outs_before + self.outs_recorded,
            inning=self.inning,
            score_diff=self.score_diff,
            rng=None,
        )
        return bool(attempt)

    def _defense_act(self, now: float) -> None:
        if self.finished or self.pending_throw is not None or self.possession is None:
            return
        holder = self.possession
        holder_xy = (float(holder.get('x', 0.0)), float(holder.get('y', 0.0)))
        base_time = max(float(now), float(holder.get('time', now)))
        running = [
            runner
            for runner in self.runners
            if runner.status == 'RUNNING' and runner.target_base in BASE_CODES
        ]

        if running:
            unprotected = [
                runner
                for runner in running
                if runner.error_protected_base != runner.target_base
            ]
            candidates = []
            for runner in unprotected:
                base = str(runner.target_base)
                seg, total = self._plan_throw_to_base(
                    holder,
                    base,
                    base_time,
                    out_attempt=True,
                    runner=runner,
                )
                if (
                    not seg.get('is_error')
                    and float(total) <= float(runner.arrival_time or 0.0) + 1e-9
                ):
                    candidates.append(
                        (
                            float(runner.arrival_time or 0.0),
                            -BASE_INDEX.get(base, 0),
                            runner.key,
                            runner,
                            seg,
                            float(total),
                            base,
                        )
                    )
            if candidates:
                candidates.sort(key=lambda item: (item[0], item[1], item[2]))
                _, _, _, runner, seg, total, base = candidates[0]
                direct_to_target = (
                    (not seg.get('is_cutoff'))
                    and str(seg.get('target_base') or '').upper() == base
                )
                if direct_to_target:
                    self._attach_runner_meta(seg, runner)
                    self._schedule_throw(seg, now, target_runner=runner)
                else:
                    self._schedule_throw(seg, now, target_runner=None)
                return

            if holder.get('fielder_id') not in ELIGIBLE_RECEIVER_SET:
                lead_pool = unprotected if unprotected else running
                lead_runner = min(
                    lead_pool,
                    key=lambda r: (
                        -BASE_INDEX.get(str(r.target_base), 0),
                        float(r.arrival_time or 0.0),
                        r.key,
                    ),
                )
                lead_base = str(lead_runner.target_base)
                seg, _ = self._plan_throw_to_base(
                    holder,
                    lead_base,
                    base_time,
                    out_attempt=False,
                    runner=None,
                )
                self._schedule_throw(seg, now, target_runner=None)
                return

            if not unprotected:
                return
            runner = min(
                unprotected,
                key=lambda r: (
                    float(r.arrival_time or 0.0),
                    -BASE_INDEX.get(str(r.target_base), 0),
                    r.key,
                ),
            )
            base = str(runner.target_base)
            seg, total = self._plan_throw_to_base(
                holder,
                base,
                base_time,
                out_attempt=True,
                runner=runner,
            )
            direct_to_target = (
                (not seg.get('is_cutoff'))
                and str(seg.get('target_base') or '').upper() == base
            )
            if direct_to_target:
                self._attach_runner_meta(seg, runner)
                self._schedule_throw(seg, now, target_runner=runner)
            else:
                self._schedule_throw(seg, now, target_runner=None)
            return

        if holder.get('fielder_id') not in ELIGIBLE_RECEIVER_SET:
            receiver_id, target_base, coords, used_cutoff = _return_target_plan(
                holder_xy, self.defense
            )
            seg = _build_segment(
                str(holder.get('fielder_id') or 'CF'),
                (float(holder.get('x', 0.0)), float(holder.get('y', 0.0)), float(holder.get('z', 0.0))),
                base_time,
                receiver_id,
                target_base,
                coords,
                self.defense,
                self.fielding_type,
                is_cutoff=used_cutoff,
                out_attempt=False,
            )
            self._schedule_throw(seg, now, target_runner=None)

    def _find_runner(self, key: Optional[str]) -> Optional[_RunnerState]:
        if not key:
            return None
        for runner in self.runners:
            if runner.key == key:
                return runner
        return None

    def _process_tag_decisions(self, now: float) -> None:
        if self._tags_processed:
            return
        self._tags_processed = True
        if self.outs_before >= 2:
            return

        def tag_gate(base_name: str, third_occupied: bool = False) -> bool:
            if base_name == 'third':
                return (
                    self.intercept_fielder_id in OUTFIELD_FIELDERS
                    and self.intercept_s >= 250.0
                )
            if base_name == 'second':
                return (
                    (not third_occupied)
                    and self.intercept_fielder_id in OUTFIELD_FIELDERS
                    and self.intercept_s >= 300.0
                )
            return False

        third = next(
            (r for r in self.runners if r.role == 'BASE_RUNNER' and r.current_base == '3B'),
            None,
        )
        second = next(
            (r for r in self.runners if r.role == 'BASE_RUNNER' and r.current_base == '2B'),
            None,
        )
        third_occupied = third is not None and third.status == 'HOLD'
        if third is not None and third.status == 'HOLD' and tag_gate('third'):
            runner_time = calculate_tag_up_time(third.speed, 90.0)
            runner_arrival = now + runner_time
            ball_arrival = self._estimate_defense_arrival('HOME', now)
            margin = float(ball_arrival) - runner_arrival - TAG_UP_SAFETY_S
            attempt, _ = judgment_attempt(
                margin,
                speed=third.speed,
                batting_aggression=self.batting_aggression,
                traits=third.traits,
                outs=self.outs_before,
                inning=self.inning,
                score_diff=self.score_diff,
                rng=None,
            )
            if attempt:
                self._schedule_leg(
                    third,
                    'HOME',
                    start_time=now,
                    duration=runner_time,
                    reason='tag_up',
                    is_force=False,
                    is_tag=True,
                )
                third_occupied = False
            else:
                third.final_reason = 'tag_up_held'
        if (
            second is not None
            and second.status == 'HOLD'
            and not third_occupied
            and tag_gate('second', third_occupied=third_occupied)
        ):
            runner_time = calculate_tag_up_time(second.speed, 90.0)
            runner_arrival = now + runner_time
            ball_arrival = self._estimate_defense_arrival('3B', now)
            margin = float(ball_arrival) - runner_arrival - TAG_UP_SAFETY_S
            attempt, _ = judgment_attempt(
                margin,
                speed=second.speed,
                batting_aggression=self.batting_aggression,
                traits=second.traits,
                outs=self.outs_before,
                inning=self.inning,
                score_diff=self.score_diff,
                rng=None,
            )
            if attempt:
                self._schedule_leg(
                    second,
                    '3B',
                    start_time=now,
                    duration=runner_time,
                    reason='tag_up',
                    is_force=False,
                    is_tag=True,
                )
            else:
                second.final_reason = 'tag_up_held'

    def _handle_runner_arrive(self, runner: _RunnerState, t: float) -> None:
        if runner.status != 'RUNNING' or not runner.target_base:
            return
        if runner.arrival_time is None or abs(float(runner.arrival_time) - float(t)) > 0.02:
            return
        base = str(runner.target_base)
        runner.current_base = base
        runner.end_base = base
        runner.final_reason = runner.leg_reason or 'hit_advance'
        runner.error_protected_base = None
        self.last_motion_time = max(self.last_motion_time, round(float(t), 3))

        if base == 'HOME':
            runner.status = 'SCORED'
            runner.scored_at = round(float(t), 3)
            runner.scored_step_reason = runner.leg_reason or 'hit_advance'
            self.scores.append(
                {
                    'runner': runner,
                    'time': round(float(t), 3),
                    'reason': runner.leg_reason or 'hit_advance',
                    'tag': bool(runner.leg_is_tag),
                }
            )
            self._maybe_schedule_end(t)
            return

        next_base = NEXT_BASE.get(base)
        if next_base and self._should_attempt_next(runner, next_base, t):
            duration = calculate_base_to_base_time(
                speed_rating=runner.speed, distance_ft=90.0
            ) * 0.85
            self._schedule_leg(
                runner,
                next_base,
                start_time=t,
                duration=duration,
                reason='extra_base',
                is_force=False,
                is_tag=False,
            )
            if self.possession is not None:
                self._defense_act(t)
            return

        runner.status = 'HOLD'
        runner.target_base = None
        runner.final_reason = runner.leg_reason or 'hit_advance'
        self._maybe_schedule_end(t)

    def _handle_possession(self, holder: Dict[str, Any], t: float) -> None:
        if self.finished:
            return
        cleaned = {
            'fielder_id': str(holder.get('fielder_id') or '').upper(),
            'x': float(holder.get('x', 0.0)),
            'y': float(holder.get('y', 0.0)),
            'z': float(holder.get('z', 0.0)),
            'time': round(float(holder.get('time', t)), 3),
        }
        cleaned['is_infielder'] = cleaned['fielder_id'] in ELIGIBLE_RECEIVER_SET
        self.possession = cleaned
        self.pending_throw = None
        if self.third_out_time is not None and (
            self.outs_before + self.outs_recorded >= 3
        ):
            self.play_end_time = round(float(self.third_out_time), 3)
            self.finished = True
            return
        if self.is_caught_fly and not self._tags_processed:
            self._process_tag_decisions(float(t))
        if self.third_out_time is not None:
            self.play_end_time = round(float(self.third_out_time), 3)
            self.finished = True
            return
        self._defense_act(float(t))
        self._maybe_schedule_end(float(t))

    def _handle_throw_arrive(self, seg: Dict[str, Any], t: float) -> None:
        if self.finished:
            return
        self.pending_throw = None
        if seg.get('is_error'):
            self.had_error = True
            self.error_type = seg.get('error_type') or 'THROW_ERROR'
            self.error_fielder_id = str(seg.get('thrower_id') or '').upper() or None
            err_runner = self._find_runner(seg.get('_target_runner_key'))
            err_base = str(seg.get('target_base') or '').upper()
            if (
                err_runner is not None
                and err_runner.status == 'RUNNING'
                and str(err_runner.target_base) == err_base
            ):
                err_runner.error_protected_base = err_base
            seg['is_out'] = False
            point = seg.get('target_point') or [0.0, 0.0, 0.0]
            receiver_id = str(seg.get('receiver_id') or '').upper()
            recovery_time = round(float(t) + ERROR_RECOVERY_S, 3)
            self._push(
                recovery_time,
                0,
                'possession',
                {
                    'fielder_id': receiver_id,
                    'x': float(point[0]),
                    'y': float(point[1]),
                    'z': float(point[2]),
                    'time': recovery_time,
                },
            )
            return

        target_base = str(seg.get('target_base') or '').upper()
        if seg.get('out_attempt') and not seg.get('is_cutoff'):
            runner = self._find_runner(seg.get('_target_runner_key'))
            if (
                runner is not None
                and runner.status == 'RUNNING'
                and str(runner.target_base) == target_base
                and float(t) <= float(runner.arrival_time or 0.0) + 1e-9
            ):
                self._mark_out(runner, float(t), seg)

        point = seg.get('target_point') or [0.0, 0.0, 0.0]
        receiver_id = str(seg.get('receiver_id') or '').upper()
        self.possession = {
            'fielder_id': receiver_id,
            'x': float(point[0]),
            'y': float(point[1]),
            'z': float(point[2]),
            'time': round(float(t), 3),
            'is_infielder': receiver_id in ELIGIBLE_RECEIVER_SET,
        }
        if self.third_out_time is not None and (
            self.outs_before + self.outs_recorded >= 3
        ):
            self.play_end_time = round(float(self.third_out_time), 3)
            self.finished = True
            return
        self._defense_act(float(t))
        self._maybe_schedule_end(float(t))

    def _has_active_baserunner(self) -> bool:
        return any(
            runner.status in ('HOLD', 'RUNNING')
            and runner.current_base in ('1B', '2B', '3B')
            for runner in self.runners
        )

    def _current_settle_window_s(self) -> float:
        return SETTLE_WINDOW_S if self._has_active_baserunner() else NO_RUNNER_SETTLE_WINDOW_S

    def _maybe_schedule_end(self, now: float) -> None:
        if self.finished or self.pending_throw is not None:
            return
        if self.possession is None:
            return
        if self.possession.get('fielder_id') not in ELIGIBLE_RECEIVER_SET:
            return
        if any(runner.status == 'RUNNING' for runner in self.runners):
            return
        settle_start = round(
            max(
                float(now),
                float(self.possession.get('time', now)),
                float(self.last_motion_time),
            ),
            3,
        )
        window = self._current_settle_window_s()
        end_time = round(settle_start + window, 3)
        self._push(
            end_time,
            2,
            'play_end',
            {'settle_start': settle_start, 'settle_window': window},
        )

    def _handle_play_end(self, t: float, payload: Any) -> None:
        if self.finished:
            return
        if self.pending_throw is not None or self.possession is None:
            return
        if self.possession.get('fielder_id') not in ELIGIBLE_RECEIVER_SET:
            return
        if any(runner.status == 'RUNNING' for runner in self.runners):
            return
        settle_start = round(
            max(
                float(payload.get('settle_start', t)) if isinstance(payload, Mapping) else float(t),
                float(self.last_motion_time),
                float(self.possession.get('time', t)),
            ),
            3,
        )
        window = self._current_settle_window_s()
        expected = round(settle_start + window, 3)
        if abs(expected - round(float(t), 3)) > 0.005:
            self._push(
                expected,
                2,
                'play_end',
                {'settle_start': settle_start, 'settle_window': window},
            )
            return
        self.settle_start_time = settle_start
        self.settle_window_used = window
        self.play_end_time = expected
        self.finished = True

    def _initial_holder(self) -> Dict[str, Any]:
        ix, iy, iz = self.intercept_point
        fielder_id = self.intercept_fielder_id or 'CF'
        return {
            'fielder_id': fielder_id,
            'x': float(ix),
            'y': float(iy),
            'z': float(iz),
            'time': self.t_intercept,
        }

    def _run(self) -> Dict[str, Any]:
        holder = self._initial_holder()
        self.initial_holder = holder

        if self.is_caught_fly:
            self.batter.status = 'OUT'
            self.batter.is_out = True
            self.batter.out_time = self.t_intercept
            self.batter.out_reason = 'batter_out'
            self.batter.end_base = None
            self.batter.final_reason = 'batter_out'
            self.outs_recorded = 1
            self.last_motion_time = self.t_intercept
            if self.outs_before + self.outs_recorded >= 3:
                self.third_out_time = self.t_intercept
                self.third_out_force = True
                self.possession = {
                    **holder,
                    'is_infielder': holder['fielder_id'] in ELIGIBLE_RECEIVER_SET,
                }
                self.play_end_time = self.t_intercept
                self.finished = True
                return self._finalize()
            self._push(self.t_intercept, 0, 'possession', holder)
        else:
            base_runners = [r for r in self.runners if r.role == 'BASE_RUNNER']
            if self.infield_grounder:
                occupied_first = any(r.start_base == '1B' for r in base_runners)
                occupied_second = any(r.start_base == '2B' for r in base_runners)
                occupied_third = any(r.start_base == '3B' for r in base_runners)
                forced = set()
                if occupied_first:
                    forced.add('1B')
                if occupied_first and occupied_second:
                    forced.add('2B')
                if occupied_first and occupied_second and occupied_third:
                    forced.add('3B')
                for runner in base_runners:
                    if runner.start_base in forced:
                        duration = (
                            calculate_base_to_base_time(
                                speed_rating=runner.speed, distance_ft=90.0
                            )
                            * 0.85
                        )
                        self._schedule_leg(
                            runner,
                            NEXT_BASE[runner.start_base],
                            start_time=0.0,
                            duration=duration,
                            reason='force_advance',
                            is_force=True,
                            is_tag=False,
                        )
                    else:
                        runner.status = 'HOLD'
                        runner.final_reason = 'held'
            else:
                for runner in base_runners:
                    duration = (
                        calculate_base_to_base_time(
                            speed_rating=runner.speed, distance_ft=90.0
                        )
                        * 0.85
                    )
                    self._schedule_leg(
                        runner,
                        NEXT_BASE[runner.start_base],
                        start_time=0.0,
                        duration=duration,
                        reason='hit_advance',
                        is_force=False,
                        is_tag=False,
                    )
            home_to_first = calculate_home_to_first_time(
                speed_rating=self.batter.speed,
                is_left_handed=self.batter_is_left_handed,
                exit_velocity_mph=self.ev,
            )
            self._schedule_leg(
                self.batter,
                '1B',
                start_time=0.0,
                duration=home_to_first,
                reason='hit_advance',
                is_force=False,
                is_tag=False,
            )
            self._push(self.t_intercept, 0, 'possession', holder)

        steps = 0
        while self.heap and not self.finished and steps < MAX_STEPS:
            t, _priority, _seq, kind, payload = heapq.heappop(self.heap)
            if float(t) > MAX_PLAY_TIME_S:
                break
            self.current_time = round(float(t), 3)
            if kind == 'runner_arrive':
                self._handle_runner_arrive(payload, self.current_time)
            elif kind == 'possession':
                self._handle_possession(payload, self.current_time)
            elif kind == 'throw_arrive':
                self._handle_throw_arrive(payload, self.current_time)
            elif kind == 'play_end':
                self._handle_play_end(self.current_time, payload)
            steps += 1

        if self.play_end_time is None:
            if self.third_out_time is not None:
                self.play_end_time = round(float(self.third_out_time), 3)
            elif (
                self.possession is not None
                and self.possession.get('fielder_id') in ELIGIBLE_RECEIVER_SET
                and not any(r.status == 'RUNNING' for r in self.runners)
            ):
                settle_start = round(
                    max(
                        float(self.current_time),
                        float(self.possession.get('time', self.current_time)),
                        float(self.last_motion_time),
                    ),
                    3,
                )
                self.settle_start_time = settle_start
                window = self._current_settle_window_s()
                self.settle_window_used = window
                self.play_end_time = round(
                    min(MAX_PLAY_TIME_S, settle_start + window), 3
                )
            else:
                self.play_end_time = round(min(MAX_PLAY_TIME_S, float(self.current_time)), 3)

        return self._finalize()

    def _finalize(self) -> Dict[str, Any]:
        allowed_scores: List[Dict[str, Any]]
        if self.third_out_time is not None:
            if self.third_out_force:
                allowed_scores = []
            else:
                allowed_scores = [
                    score
                    for score in self.scores
                    if float(score['time']) < float(self.third_out_time) - 1e-9
                ]
        else:
            allowed_scores = list(self.scores)
        allowed_keys = {score['runner'].key for score in allowed_scores}

        for runner in self.runners:
            if runner.status == 'RUNNING':
                runner.status = 'HOLD'
                runner.end_base = runner.current_base
                runner.target_base = None
                runner.arrival_time = None
                runner.final_reason = runner.final_reason or 'held'
            if runner.status == 'SCORED':
                runner.scored = runner.key in allowed_keys
                runner.end_base = 'HOME'
                if runner.scored:
                    runner.final_reason = runner.scored_step_reason or runner.final_reason or 'hit_advance'
                else:
                    runner.final_reason = 'run_disallowed'
            elif runner.status == 'OUT':
                runner.scored = False
                runner.end_base = runner.out_base
                runner.final_reason = runner.out_reason or 'batter_out'
            else:
                runner.scored = False
                if runner.current_base in ('1B', '2B', '3B'):
                    runner.end_base = runner.current_base
                if runner.role == 'BATTER_RUNNER':
                    if not runner.end_base or runner.end_base == 'HOME':
                        runner.end_base = runner.current_base if runner.current_base in ('1B', '2B', '3B') else None
                if runner.final_reason is None:
                    if runner.end_base == runner.start_base:
                        runner.final_reason = 'held'
                    elif runner.leg_reason:
                        runner.final_reason = runner.leg_reason
                    else:
                        runner.final_reason = 'hit_advance'

        def field_name(code: Optional[str]) -> Optional[str]:
            if code is None:
                return None
            code_u = str(code).upper()
            if code_u == 'HOME':
                return 'HOME'
            return BASE_FIELD.get(code_u, str(code).lower())

        entries: List[Dict[str, Any]] = []
        events: List[Dict[str, Any]] = []
        for runner in self.runners:
            is_batter = runner.role == 'BATTER_RUNNER'
            if is_batter:
                start_field = 'HOME'
                if runner.is_out:
                    end_field = None
                elif runner.status == 'SCORED':
                    end_field = 'HOME'
                else:
                    end_field = field_name(runner.end_base)
            else:
                start_field = field_name(runner.start_base)
                if runner.is_out:
                    end_field = field_name(runner.out_base)
                elif runner.status == 'SCORED':
                    end_field = 'HOME'
                else:
                    end_field = field_name(runner.end_base) or field_name(runner.current_base)

            if runner.is_out:
                event_reason = 'batter_out' if is_batter else (runner.out_reason or 'out')
                event_safe = False
            elif runner.status == 'SCORED' and not runner.scored:
                event_reason = 'run_disallowed'
                event_safe = False
            elif runner.status == 'SCORED':
                event_reason = runner.final_reason or 'hit_advance'
                event_safe = True
            else:
                event_safe = True
                if not is_batter and start_field == end_field:
                    event_reason = 'held'
                else:
                    event_reason = runner.final_reason or 'hit_advance'

            if is_batter and not runner.is_out:
                ev_start = 'HOME'
                ev_end = end_field
            elif is_batter and runner.is_out:
                ev_start = None
                ev_end = None
            else:
                ev_start = start_field
                ev_end = end_field

            event = {
                'runner_id': runner.runner_id,
                'runner_name': runner.name,
                'start_base': ev_start,
                'end_base': ev_end,
                'reason': event_reason,
                'safe': event_safe,
            }
            events.append(event)

            entries.append(
                {
                    'key': runner.key,
                    'runner_id': runner.runner_id,
                    'name': runner.name,
                    'speed': runner.speed,
                    'role': runner.role,
                    'start_base': start_field,
                    'start_base_code': runner.start_base,
                    'end_base': end_field,
                    'end_base_code': runner.end_base,
                    'out_base': field_name(runner.out_base),
                    'is_out': bool(runner.is_out),
                    'out_reason': runner.out_reason,
                    'scored': bool(runner.scored),
                    'safe': not runner.is_out,
                    'reason': event_reason,
                    'out_reason_label': runner.out_reason,
                    'arrival_time_s': runner.out_time
                    if runner.is_out
                    else (runner.scored_at if runner.scored_at is not None else runner.arrival_time),
                }
            )

        batter_entry = next(
            (entry for entry in entries if entry['role'] == 'BATTER_RUNNER'),
            None,
        )
        other_outs = [
            entry
            for entry in entries
            if entry['is_out'] and entry['role'] != 'BATTER_RUNNER'
        ]
        batter_out = bool(batter_entry and batter_entry['is_out'])
        if self.is_caught_fly:
            call = 'IN_PLAY_OUT'
        elif batter_out:
            call = 'DOUBLE_PLAY' if other_outs else 'IN_PLAY_OUT'
        elif self.had_error:
            call = 'ERROR'
        elif any(entry.get('out_reason') == 'force_out' for entry in other_outs):
            call = 'FIELDERS_CHOICE'
        else:
            end_code = str(batter_entry.get('end_base_code') or '1B') if batter_entry else '1B'
            call = {
                '1B': 'SINGLE',
                '2B': 'DOUBLE',
                '3B': 'TRIPLE',
                'HOME': 'HOME_RUN',
                'first': 'SINGLE',
                'second': 'DOUBLE',
                'third': 'TRIPLE',
            }.get(end_code, 'SINGLE')

        runs = len(allowed_scores)
        rbi = 0 if call == 'ERROR' else runs
        run_scorers = [
            {'id': entry['runner_id'], 'name': entry['name']}
            for entry in entries
            if entry['scored'] and entry['safe']
        ]
        out_runners = [
            {'id': entry['runner_id'], 'name': entry['name']}
            for entry in entries
            if entry['is_out']
        ]
        double_play = call == 'DOUBLE_PLAY'
        fielders_choice = call == 'FIELDERS_CHOICE'
        error_value: Optional[str]
        if call == 'ERROR':
            error_value = self.error_type or 'THROW_ERROR'
        else:
            error_value = self.error_type if self.had_error else None
        sac_fly = bool(
            self.is_caught_fly
            and self.outs_before < 2
            and any(score.get('tag') and score['runner'].key in allowed_keys for score in self.scores)
        )
        is_clean_hit = bool(
            call in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN') and not self.had_error
        )
        force_play = bool(
            self.first_occupied and self.outs_before < 2 and not self.is_caught_fly
        )

        throws_out = []
        for throw in self.throws:
            cleaned = {
                key: value
                for key, value in throw.items()
                if not str(key).startswith('_')
            }
            if (
                str(cleaned.get('target_base') or '') in BASE_CODES
                and not cleaned.get('is_cutoff')
            ):
                cleaned.pop('target_point', None)
            if not cleaned.get('error_type'):
                cleaned.pop('error_type', None)
            if not cleaned.get('is_cutoff'):
                cleaned.pop('is_cutoff', None)
            if not cleaned.get('is_unassisted'):
                cleaned.pop('is_unassisted', None)
            cleaned.pop('is_close_play', None)
            throws_out.append(cleaned)

        pursuer_id = str(self.intercept_fielder_id or 'CF').upper()
        first_cutoff = next(
            (t for t in self.throws if t.get('is_cutoff') and t.get('target_point')),
            None,
        )
        cutoff_payload: Optional[Dict[str, Any]] = None
        cutoff_id: Optional[str] = None
        if first_cutoff is not None:
            cp = first_cutoff.get('target_point') or [0.0, 0.0, 5.0]
            cutoff_id = str(first_cutoff.get('receiver_id') or '').upper() or None
            if cutoff_id is not None:
                cutoff_payload = {
                    'fielder_id': cutoff_id,
                    'target': [round(float(cp[0]), 1), round(float(cp[1]), 1)],
                    'intended_base': str(first_cutoff.get('target_base') or '2B').upper(),
                }
        first_cover = 'P' if (pursuer_id == '1B' or cutoff_id == '1B') else '1B'
        if pursuer_id in ('2B', 'SS'):
            second_exclude: Optional[str] = pursuer_id
        elif cutoff_id in ('2B', 'SS'):
            second_exclude = cutoff_id
        else:
            second_exclude = pursuer_id
        second_cover = _base_receiver_id(
            '2B',
            (float(self.intercept_point[0]), float(self.intercept_point[1])),
            self.defense,
            exclude_id=second_exclude,
        )
        active_bases = set(self.targeted_bases)
        for throw in self.throws:
            tb = str(throw.get('target_base') or '').upper()
            if tb in BASE_CODES and not throw.get('is_cutoff'):
                active_bases.add(tb)
        busy_fielders = {pursuer_id}
        if cutoff_id is not None:
            busy_fielders.add(cutoff_id)
        assigned_covers: set[str] = set()

        def _pick_cover(candidates: Tuple[str, ...], fallback: str) -> str:
            for candidate in candidates:
                if candidate not in busy_fielders and candidate not in assigned_covers:
                    return candidate
            for candidate in candidates:
                if candidate not in busy_fielders:
                    return candidate
            return fallback

        covers_payload: Dict[str, Dict[str, Any]] = {}
        if '1B' in active_bases:
            assigned_covers.add(first_cover)
            covers_payload['1B'] = {
                'fielder_id': first_cover,
                'target': [round(BASE_COORDINATES['1B'][0], 1), round(BASE_COORDINATES['1B'][1], 1)],
            }
        if '2B' in active_bases:
            assigned_covers.add(second_cover)
            covers_payload['2B'] = {
                'fielder_id': second_cover,
                'target': [round(BASE_COORDINATES['2B'][0], 1), round(BASE_COORDINATES['2B'][1], 1)],
            }
        if '3B' in active_bases:
            third_cover = _pick_cover(('3B', 'SS', 'P'), '3B')
            assigned_covers.add(third_cover)
            covers_payload['3B'] = {
                'fielder_id': third_cover,
                'target': [round(BASE_COORDINATES['3B'][0], 1), round(BASE_COORDINATES['3B'][1], 1)],
            }
        if 'HOME' in active_bases:
            home_cover = _pick_cover(('C', 'P'), 'C')
            assigned_covers.add(home_cover)
            covers_payload['HOME'] = {
                'fielder_id': home_cover,
                'target': [round(BASE_COORDINATES['HOME'][0], 1), round(BASE_COORDINATES['HOME'][1], 1)],
            }
        fielding_roles: Dict[str, Any] = {
            'pursuer': pursuer_id,
            'cutoff': cutoff_payload,
            'covers': covers_payload,
        }

        legacy_source = None
        if not self.is_caught_fly:
            for throw in self.throws:
                if throw.get('out_attempt') and throw.get('target_base') in BASE_CODES:
                    legacy_source = throw
                    break
            if legacy_source is None and self.throws:
                legacy_source = self.throws[0]
        legacy_throw = None
        if legacy_source is not None:
            legacy_throw = {
                'thrower_id': legacy_source.get('thrower_id'),
                'target_base': legacy_source.get('target_base'),
                'ball_arrival_time_s': legacy_source.get('ball_arrival_time_s'),
                'is_error': legacy_source.get('is_error'),
                'runner_arrival_time_s': legacy_source.get('runner_arrival_time_s'),
                'margin_s': legacy_source.get('margin_s'),
                'is_out': legacy_source.get('is_out'),
                'is_close_play': legacy_source.get('is_close_play'),
            }
            if legacy_source.get('error_type'):
                legacy_throw['error_type'] = legacy_source.get('error_type')

        final_holder_id = self.possession.get('fielder_id') if self.possession else None
        possession_payload = {
            'fielder_id': final_holder_id,
            'possession_time_s': self.possession.get('time') if self.possession else None,
            'eligible_infielder': bool(final_holder_id in ELIGIBLE_RECEIVER_SET),
            'settle_end_time_s': self.play_end_time if self.settle_start_time is not None else None,
        }

        play_end_time = round(float(self.play_end_time or 0.0), 3)
        return {
            'call': call,
            'runs': runs,
            'rbi': rbi,
            'outs_recorded': self.outs_recorded,
            'events': events,
            'run_scorers': run_scorers,
            'out_runners': out_runners,
            'double_play': double_play,
            'fielders_choice': fielders_choice,
            'error': error_value,
            'error_fielder_id': self.error_fielder_id,
            'sac_fly': sac_fly,
            'result_override': None,
            'description_suffix': None,
            'runners': entries,
            'throws': throws_out,
            'legacy_throw': legacy_throw,
            'throw_times_s': (
                {}
                if self.is_caught_fly
                else {str(k): round(float(v), 3) for k, v in self.throw_times_s.items()}
            ),
            'possession': possession_payload,
            'settle_window_s': (
                self.settle_window_used
                if self.settle_window_used is not None
                else self._current_settle_window_s()
            ),
            'play_end_time_s': play_end_time,
            'is_clean_hit': is_clean_hit,
            'force_play': force_play,
            'had_error': self.had_error,
            'first_occupied': self.first_occupied,
            'intercept_fielder_id': self.intercept_fielder_id,
            'final_fielder_id': final_holder_id,
            'is_caught_fly': bool(self.is_caught_fly),
            'fielding_roles': fielding_roles,
        }


def simulate_play(
    *,
    ball_flight: Mapping[str, Any],
    intercept: Any,
    spray_deg: float,
    defense: Any,
    bases: Optional[Mapping[str, Any]] = None,
    runners: Optional[Sequence[bool]] = None,
    batter_runner: Any = None,
    batter_speed: float = 75.0,
    outs: int = 0,
    inning: int = 1,
    score_diff: int = 0,
    launch_angle_deg: float = 0.0,
    exit_velocity_mph: float = 90.0,
    is_caught_fly: Optional[bool] = None,
    batting_aggression: float = 1.0,
) -> Dict[str, Any]:
    """Runs the deterministic post-intercept play simulation."""
    simulator = _PlaySimulator(
        ball_flight=ball_flight if isinstance(ball_flight, Mapping) else {},
        intercept=intercept,
        defense=defense,
        bases=bases,
        runners=runners,
        batter_runner=batter_runner,
        batter_speed=batter_speed,
        outs=outs,
        inning=inning,
        score_diff=score_diff,
        launch_angle_deg=launch_angle_deg,
        exit_velocity_mph=exit_velocity_mph,
        is_caught_fly=is_caught_fly,
        batting_aggression=batting_aggression,
    )
    return simulator._run()
