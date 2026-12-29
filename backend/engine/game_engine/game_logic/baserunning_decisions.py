"""
Pure baserunner decision planning and judgment helpers.

The planner answers which runners have a legitimate choice on a play (after
hard safety gates) and what a conservative/automatic runner policy would do.
It is deliberately free of game-state mutation so both the automatic resolver
and the manual runner-decision API share one source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import random
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from ...models.baserunner import Baserunner, coerce_bases, coerce_runner
from ..physics.fielder_throw import (
    BASE_COORDINATES,
    calculate_transfer_time,
    solve_relay_throw,
)
from ..physics.runner_timing import calculate_base_to_base_time, calculate_tag_up_time


MIN_ELIGIBILITY_SPEED_PRODUCT = 66.0
GO_MARGIN_S = 0.20
HOLD_MARGIN_S = -0.50
INFIELD_DISTANCE_THRESHOLD_FT = 165.0
TAG_UP_THIRD_DEPTH_FT = 250.0
TAG_UP_SECOND_DEPTH_FT = 300.0
INFIELD_FIELDERS = frozenset({'P', 'C', '1B', '2B', '3B', 'SS'})
OUTFIELD_FIELDERS = frozenset({'LF', 'CF', 'RF'})
CATCH_TYPES = ('ROUTINE_FLY_CATCH', 'RUNNING_CATCH', 'SLIDING_CATCH', 'WALL_LEAP')

BASE_NAMES = {1: 'first', 2: 'second', 3: 'third'}
BASE_LABELS = {1: 'first', 2: 'second', 3: 'third', 4: 'HOME'}
BASE_INDEX = {'first': 1, 'second': 2, 'third': 3}
HIT_BASES = {'SINGLE': 1, 'DOUBLE': 2, 'TRIPLE': 3, 'HOME_RUN': 4}
THROW_TARGET_CODES = {
    'HOME': 'HOME',
    '1B': '1B',
    'SECOND': '2B',
    '2B': '2B',
    'THIRD': '3B',
    '3B': '3B',
}


class RunnerIntent(str, Enum):
    AUTO = 'AUTO'
    ADVANCE = 'ADVANCE'
    HOLD = 'HOLD'
    TAG_UP = 'TAG_UP'
    RETURN = 'RETURN'


class BaserunningControlMode(str, Enum):
    AUTO = 'AUTO'
    MANUAL = 'MANUAL'


class RunnerDecisionError(ValueError):
    """Raised when a manual runner decision is invalid or blocked."""


@dataclass(frozen=True)
class RunnerDecision:
    """One eligible runner choice (or the automatic evaluation of it)."""

    decision_id: str
    runner_id: Any
    runner_name: str
    from_base: str
    target_base: str
    kind: str
    options: Tuple[str, ...]
    auto_intent: str
    margin_s: float = 0.0
    runner_time_s: float = 0.0
    ball_time_s: float = 0.0
    auto_probability: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            'decision_id': self.decision_id,
            'runner_id': self.runner_id,
            'runner_name': self.runner_name,
            'from_base': self.from_base,
            'target_base': self.target_base,
            'kind': self.kind,
            'options': list(self.options),
            'auto_intent': self.auto_intent,
        }


def normalize_intent(value: Any) -> RunnerIntent:
    if isinstance(value, RunnerIntent):
        return value
    text = str(value or '').strip().upper()
    try:
        return RunnerIntent(text)
    except ValueError as error:
        raise RunnerDecisionError(f'Unknown runner intent: {value!r}') from error


def normalize_control_mode(value: Any) -> BaserunningControlMode:
    if isinstance(value, BaserunningControlMode):
        return value
    text = str(value or '').strip().upper()
    try:
        return BaserunningControlMode(text)
    except ValueError as error:
        raise RunnerDecisionError(f'Unknown baserunning control mode: {value!r}') from error


def make_decision_id(from_base: str, target_base: str, runner: Any) -> str:
    runner_obj = coerce_runner(runner)
    rid = getattr(runner_obj, 'id', None)
    if rid is None:
        rid = getattr(runner_obj, 'name', None) or 'runner'
    return f"{from_base}:{target_base}:{rid}"


def runner_speed(runner: Any, default: float = 65.0) -> float:
    runner_obj = coerce_runner(runner)
    if runner_obj is None:
        return float(default)
    return max(0.0, min(100.0, float(runner_obj.speed)))


def is_caught_fly(result: str, batted_ball: Optional[Dict[str, Any]]) -> bool:
    if str(result or '').upper() != 'IN_PLAY_OUT' or not isinstance(batted_ball, dict):
        return False
    fielding_type = str(batted_ball.get('fielding_type') or '').upper()
    if fielding_type in CATCH_TYPES:
        return True
    fielder_id = str(batted_ball.get('fielder_id') or '').upper()
    try:
        launch = float(batted_ball.get('launch_angle_deg') or 0.0)
        distance = float(batted_ball.get('distance_ft') or 0.0)
    except (TypeError, ValueError):
        return False
    return (
        batted_ball.get('is_clean_hit') is False
        and fielder_id in OUTFIELD_FIELDERS
        and launch >= 10.0
        and distance >= 180.0
    )


def _finite_float(value: Any) -> Optional[float]:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _point_from_batted_ball(batted_ball: Mapping[str, Any]) -> Optional[Tuple[float, float, float]]:
    intercept_point = batted_ball.get('intercept_point')
    if isinstance(intercept_point, (list, tuple)) and len(intercept_point) >= 2:
        x = _finite_float(intercept_point[0])
        y = _finite_float(intercept_point[1])
        z = _finite_float(intercept_point[2]) if len(intercept_point) > 2 else 3.0
        if x is not None and y is not None:
            return (x, y, z if z is not None else 3.0)
    lx = _finite_float(batted_ball.get('landing_x_ft'))
    ly = _finite_float(batted_ball.get('landing_y_ft'))
    if lx is not None and ly is not None:
        return (lx, ly, 3.0)
    return None


def _ball_distance(batted_ball: Mapping[str, Any]) -> Optional[float]:
    distances = []
    distance = _finite_float(batted_ball.get('distance_ft'))
    if distance is not None:
        distances.append(max(0.0, distance))
    point = _point_from_batted_ball(batted_ball)
    if point is not None:
        distances.append(math.hypot(point[0], point[1]))
    return max(distances) if distances else None


def _arm_rating(defense: Any, fielder_id: str) -> float:
    if defense is None:
        return 65.0
    fid = str(fielder_id or '').upper()
    if isinstance(defense, dict):
        arms = defense.get('arms') or defense.get('arm_by_position') or {}
        try:
            return float(arms.get(fid, defense.get('default_arm', 65.0)))
        except (TypeError, ValueError):
            return 65.0
    getter = getattr(defense, 'get_fielder', None)
    if callable(getter):
        state = getter(fid)
        player = getattr(state, 'player', None)
        if player is not None and hasattr(player, 'get_defensive_rating'):
            try:
                return float(player.get_defensive_rating('arm_strength'))
            except Exception:
                return 65.0
    return 65.0


def _target_code(target_base: Any) -> str:
    text = str(target_base or '').upper().strip()
    if text in BASE_COORDINATES:
        return text
    if text in THROW_TARGET_CODES:
        return THROW_TARGET_CODES[text]
    if text == 'HOME':
        return 'HOME'
    return text or 'HOME'


def _explicit_throw_time(
    batted_ball: Mapping[str, Any],
    target_base: str,
) -> Optional[float]:
    code = _target_code(target_base)
    target_upper = str(target_base or '').upper()
    throw_times = batted_ball.get('throw_times_s') or batted_ball.get('throw_times') or {}
    if isinstance(throw_times, dict):
        for key in (code, target_upper, target_upper.lower()):
            if key in throw_times:
                value = _finite_float(throw_times[key])
                if value is not None and value >= 0.0:
                    return value
    throw = batted_ball.get('throw')
    if isinstance(throw, dict):
        throw_target = str(throw.get('target_base', '') or '').upper()
        if _target_code(throw_target) == code:
            if throw.get('is_error'):
                return 1e6
            value = _finite_float(throw.get('ball_arrival_time_s'))
            if value is not None and value >= 0.0:
                return value
    return None


def throw_time_to_base(
    batted_ball: Optional[Mapping[str, Any]],
    target_base: str,
    defense: Any,
    *,
    from_contact: bool = True,
) -> Optional[float]:
    """Estimates ball arrival time at a base from trace/arm kinematics.

    Returns ``None`` when required trace data is missing so callers can fail
    safe (no speculative runner attempt).
    """
    if not isinstance(batted_ball, Mapping):
        return None
    explicit = _explicit_throw_time(batted_ball, target_base)
    if explicit is not None:
        return explicit

    point = _point_from_batted_ball(batted_ball)
    if point is None:
        return None
    x, y, z = point
    code = _target_code(target_base)
    target_pos = BASE_COORDINATES.get(code)
    if target_pos is None:
        return None

    t_intercept_raw = batted_ball.get('hang_time_s')
    t_intercept = _finite_float(t_intercept_raw)
    if t_intercept is None:
        t_intercept = _finite_float(batted_ball.get('t_intercept'))
    if t_intercept is None and from_contact:
        return None
    base_time = max(0.0, t_intercept or 0.0) if from_contact else 0.0

    fielder_id = str(
        batted_ball.get('fielder_id')
        or batted_ball.get('thrower_id')
        or ''
    ).strip().upper()
    fielding_type = str(batted_ball.get('fielding_type') or 'GROUND_SCOOP').upper()

    fielder = None
    use_solver = False
    if defense is not None and not isinstance(defense, dict):
        getter = getattr(defense, 'get_fielder', None)
        if callable(getter) and fielder_id:
            state = getter(fielder_id)
            fielder = getattr(state, 'player', None)
            use_solver = fielder is not None or hasattr(defense, 'infielders')

    if use_solver:
        try:
            relay = solve_relay_throw(
                fielder_id or 'CF',
                x,
                y,
                z,
                base_time,
                code,
                defense=defense,
                fielder=fielder,
                rng=None,
                error_probability=0.0,
            )
            arrival = max(0.0, float(relay.ball_arrival_time_s))
            if relay.is_error:
                arrival += 0.35
            return arrival
        except Exception:
            pass

    arm = _arm_rating(defense, fielder_id or 'CF')
    throw_mph = 70.0 + (arm / 100.0) * 32.0
    throw_fps = throw_mph * 1.46667 * 0.95
    if fielder is not None:
        try:
            throw_mph = float(fielder.get_throw_speed_mph())
            throw_fps = throw_mph * 1.46667 * 0.95
        except Exception:
            pass
    if fielder is not None:
        try:
            transfer = float(fielder.get_transfer_time_s())
        except Exception:
            transfer = calculate_transfer_time(65.0, fielding_type, 65.0)
    else:
        transfer = calculate_transfer_time(65.0, fielding_type, 65.0)
    throw_distance = math.hypot(target_pos[0] - x, target_pos[1] - y)
    flight = max(0.15, throw_distance / max(1e-6, throw_fps))
    return base_time + transfer + flight


def extra_base_opportunity(result: str, start_idx: int) -> Optional[Tuple[int, str]]:
    """Returns (target_idx, target_label) for a runner's extra-base chance."""
    normalized = str(result or '').upper()
    if normalized == 'SINGLE' and start_idx == 2:
        return 4, 'HOME'
    if normalized == 'DOUBLE' and start_idx == 1:
        return 4, 'HOME'
    if normalized == 'SINGLE' and start_idx == 1:
        return 3, BASE_LABELS[3]
    return None


def hard_extra_base_gate(
    batted_ball: Optional[Mapping[str, Any]],
    result: str,
) -> bool:
    """Hard safety gate: clean outfield ball past the infield."""
    if not isinstance(batted_ball, Mapping):
        return False
    if str(result or '').upper() not in ('SINGLE', 'DOUBLE'):
        return False
    if batted_ball.get('is_clean_hit') is not True:
        return False
    fielder_id = str(
        batted_ball.get('fielder_id') or batted_ball.get('thrower_id') or ''
    ).strip().upper()
    fielding_type = str(batted_ball.get('fielding_type') or '').upper()
    if fielder_id in INFIELD_FIELDERS:
        return False
    if fielding_type in ('FOUL', 'HOME_RUN'):
        return False
    if fielder_id in OUTFIELD_FIELDERS:
        return True
    if fielder_id:
        return False
    if fielding_type in ('GROUND_SCOOP', 'BACKHAND_PICK'):
        return False
    distance = _ball_distance(batted_ball)
    if distance is None:
        return False
    return distance >= INFIELD_DISTANCE_THRESHOLD_FT


def hard_tag_up_gate(
    batted_ball: Optional[Mapping[str, Any]],
    start_base: str,
    *,
    outs: int,
    third_occupied: bool = False,
) -> bool:
    if int(outs or 0) >= 2 or not isinstance(batted_ball, Mapping):
        return False
    if start_base == 'third':
        fielder_id = str(batted_ball.get('fielder_id') or '').strip().upper()
        depth = _finite_float(batted_ball.get('distance_ft')) or 0.0
        return depth >= TAG_UP_THIRD_DEPTH_FT and fielder_id in OUTFIELD_FIELDERS
    if start_base == 'second':
        if third_occupied:
            return False
        throw_times = batted_ball.get('throw_times_s') or {}
        explicit_third = isinstance(throw_times, Mapping) and any(
            key in throw_times for key in ('3B', '3b', 'third', 'THIRD')
        )
        depth = _finite_float(batted_ball.get('distance_ft')) or 0.0
        fielder_id = str(batted_ball.get('fielder_id') or '').strip().upper()
        return explicit_third or (depth >= TAG_UP_SECOND_DEPTH_FT and fielder_id in OUTFIELD_FIELDERS)
    return False


def _judgment_probability(
    margin_s: float,
    *,
    speed: float,
    batting_aggression: float,
    traits: Sequence[str],
    outs: int,
    inning: int,
    score_diff: int,
) -> float:
    if margin_s >= GO_MARGIN_S:
        return 1.0
    if margin_s <= HOLD_MARGIN_S:
        return 0.0
    base = (margin_s - HOLD_MARGIN_S) / (GO_MARGIN_S - HOLD_MARGIN_S)
    agg = max(0.5, min(1.5, float(batting_aggression or 1.0)))
    trait_mod = 0.0
    for trait in traits or ():
        name = str(trait or '').lower()
        if any(token in name for token in ('aggressive', 'aggression', 'burner', 'speedster', 'instinct')):
            trait_mod += 0.05
        elif any(token in name for token in ('cautious', 'conservative', 'slow')):
            trait_mod -= 0.05
    context_mod = 0.0
    if int(outs or 0) >= 2:
        context_mod -= 0.02
    if int(score_diff or 0) < 0:
        context_mod += 0.03
    elif int(score_diff or 0) > 0:
        context_mod -= 0.02
    probability = base * agg + trait_mod + context_mod
    return max(0.0, min(1.0, probability))


def judgment_attempt(
    margin_s: float,
    *,
    speed: float,
    batting_aggression: float,
    traits: Sequence[str] = (),
    outs: int = 0,
    inning: int = 1,
    score_diff: int = 0,
    rng: Any = None,
) -> Tuple[bool, float]:
    """Returns (attempt, probability) for an already-hard-gated decision."""
    if speed * float(batting_aggression or 1.0) < MIN_ELIGIBILITY_SPEED_PRODUCT:
        return False, 0.0
    if margin_s <= HOLD_MARGIN_S:
        return False, 0.0
    if margin_s >= GO_MARGIN_S:
        return True, 1.0
    probability = _judgment_probability(
        margin_s,
        speed=speed,
        batting_aggression=batting_aggression,
        traits=traits,
        outs=outs,
        inning=inning,
        score_diff=score_diff,
    )
    if rng is None:
        return probability >= 0.5, probability
    try:
        roll = rng.random()
    except Exception:
        roll = random.random()
    return bool(roll < probability), probability


def build_runner_decision(
    *,
    runner: Any,
    from_base: str,
    target_base: str,
    target_idx: int,
    kind: str,
    batted_ball: Optional[Mapping[str, Any]],
    defense: Any,
    batting_aggression: float = 1.0,
    outs: int = 0,
    inning: int = 1,
    score_diff: int = 0,
    rng: Any = None,
    from_contact: bool = True,
) -> Optional[RunnerDecision]:
    runner_obj = coerce_runner(runner)
    if runner_obj is None:
        return None
    speed = runner_speed(runner_obj)
    if kind == 'EXTRA_BASE':
        start_idx = BASE_INDEX.get(from_base, 1)
        legs = max(1, target_idx - start_idx)
        runner_time = legs * calculate_base_to_base_time(speed, 90.0) * 0.85
        options = (RunnerIntent.ADVANCE.value, RunnerIntent.HOLD.value)
        go_intent = RunnerIntent.ADVANCE.value
    elif kind == 'TAG_UP':
        runner_time = calculate_tag_up_time(speed, 90.0)
        options = (RunnerIntent.TAG_UP.value, RunnerIntent.HOLD.value)
        go_intent = RunnerIntent.TAG_UP.value
    else:
        return None

    ball_time = throw_time_to_base(
        batted_ball,
        target_base,
        defense,
        from_contact=from_contact,
    )
    if ball_time is None:
        return None
    margin = float(ball_time - runner_time)
    attempt, probability = judgment_attempt(
        margin,
        speed=speed,
        batting_aggression=batting_aggression,
        traits=runner_obj.traits,
        outs=outs,
        inning=inning,
        score_diff=score_diff,
        rng=rng,
    )
    auto_intent = go_intent if attempt else RunnerIntent.HOLD.value
    return RunnerDecision(
        decision_id=make_decision_id(from_base, target_base, runner_obj),
        runner_id=runner_obj.id,
        runner_name=runner_obj.name,
        from_base=from_base,
        target_base=target_base,
        kind=kind,
        options=options,
        auto_intent=auto_intent,
        margin_s=margin,
        runner_time_s=runner_time,
        ball_time_s=float(ball_time),
        auto_probability=probability,
    )


def validate_intent_for_decision(decision: RunnerDecision, intent: Any) -> RunnerIntent:
    normalized = normalize_intent(intent)
    if normalized is RunnerIntent.AUTO:
        return normalized
    if normalized is RunnerIntent.RETURN:
        normalized = RunnerIntent.HOLD
    allowed = {str(option).upper() for option in decision.options}
    if normalized.value not in allowed:
        raise RunnerDecisionError(
            f"Intent {normalized.value} is not valid for {decision.kind} decision "
            f"{decision.decision_id} (allowed: {', '.join(sorted(allowed))})"
        )
    return normalized


def plan_runner_decisions(
    bases: Mapping[str, Any],
    batter_runner: Any,
    outs: int,
    result: str,
    *,
    batted_ball: Optional[Mapping[str, Any]] = None,
    defense: Any = None,
    batting_aggression: float = 1.0,
    rng: Any = None,
    inning: int = 1,
    score_diff: int = 0,
) -> list[RunnerDecision]:
    """Returns all hard-gated decision opportunities for this play."""
    normalized = str(result or '').upper()
    normalized_bases = coerce_bases(bases)
    decisions: list[RunnerDecision] = []

    if normalized in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN'):
        bases_taken = {'SINGLE': 1, 'DOUBLE': 2, 'TRIPLE': 3, 'HOME_RUN': 4}[normalized]
        if normalized in ('TRIPLE', 'HOME_RUN'):
            return decisions
        occupied: set[int] = set()
        for start_idx in (3, 2, 1):
            start_base = BASE_NAMES[start_idx]
            runner = normalized_bases.get(start_base)
            if not runner:
                continue
            candidate = start_idx + bases_taken
            if candidate >= 4:
                continue
            opportunity = extra_base_opportunity(normalized, start_idx)
            if opportunity is not None and hard_extra_base_gate(batted_ball, normalized):
                target_idx, target_label = opportunity
                destination_free = target_idx == 4 or target_idx not in occupied
                if destination_free:
                    decision = build_runner_decision(
                        runner=runner,
                        from_base=start_base,
                        target_base=target_label,
                        target_idx=target_idx,
                        kind='EXTRA_BASE',
                        batted_ball=batted_ball,
                        defense=defense,
                        batting_aggression=batting_aggression,
                        outs=outs,
                        inning=inning,
                        score_diff=score_diff,
                        rng=rng,
                        from_contact=True,
                    )
                    if decision is not None:
                        decisions.append(decision)
                        # Plan occupancy using the automatic outcome.
                        if decision.auto_intent != RunnerIntent.HOLD.value:
                            if decision.margin_s >= 0.0:
                                if target_idx < 4:
                                    occupied.add(target_idx)
                                continue
                            # Automatic out attempting extra base vacates the base.
                            continue
            occupied.add(candidate)
        return decisions

    if normalized == 'IN_PLAY_OUT' and is_caught_fly(normalized, dict(batted_ball or {})):
        if int(outs or 0) >= 2:
            return decisions
        batted = dict(batted_ball or {})
        third = normalized_bases.get('third')
        third_occupied = bool(third)
        if third and hard_tag_up_gate(batted, 'third', outs=outs):
            decision = build_runner_decision(
                runner=third,
                from_base='third',
                target_base='HOME',
                target_idx=4,
                kind='TAG_UP',
                batted_ball=batted,
                defense=defense,
                batting_aggression=batting_aggression,
                outs=outs,
                inning=inning,
                score_diff=score_diff,
                rng=rng,
                from_contact=False,
            )
            if decision is not None:
                decisions.append(decision)
                if decision.auto_intent != RunnerIntent.HOLD.value:
                    third_occupied = False
        second = normalized_bases.get('second')
        if second and not third_occupied and hard_tag_up_gate(
            batted, 'second', outs=outs, third_occupied=third_occupied
        ):
            decision = build_runner_decision(
                runner=second,
                from_base='second',
                target_base='third',
                target_idx=3,
                kind='TAG_UP',
                batted_ball=batted,
                defense=defense,
                batting_aggression=batting_aggression,
                outs=outs,
                inning=inning,
                score_diff=score_diff,
                rng=rng,
                from_contact=False,
            )
            if decision is not None:
                decisions.append(decision)
        return decisions

    return decisions
