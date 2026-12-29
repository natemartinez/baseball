"""
Base Running Logic.

Pure functions for advancing runners on base hits, walks, caught flies,
force plays, fielder's choices, double plays, and errors.

Legacy helpers (`advance_on_hit`, `advance_on_walk`) remain available.
The unified resolver returns a `BaserunningResult` without mutating inputs.
"""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...models.baserunner import Baserunner, coerce_bases, coerce_runner
from .baserunning_decisions import (
    BASE_INDEX,
    BASE_LABELS,
    BASE_NAMES,
    CATCH_TYPES,
    HIT_BASES,
    RunnerDecisionError,
    RunnerIntent,
    build_runner_decision,
    extra_base_opportunity,
    hard_extra_base_gate,
    hard_tag_up_gate,
    is_caught_fly as _is_caught_fly_impl,
    normalize_intent,
    runner_speed as _runner_speed_impl,
    throw_time_to_base as _throw_time_to_base_impl,
    validate_intent_for_decision,
)

EMPTY_BASES: Dict[str, Any] = {'first': None, 'second': None, 'third': None}


@dataclass(frozen=True)
class BaserunningResult:
    """Pure result of resolving all runner movement on one play."""

    bases: Dict[str, Any]
    runs: int = 0
    rbi: int = 0
    outs_recorded: int = 0
    events: List[Dict[str, Any]] = field(default_factory=list)
    run_scorers: List[Dict[str, Any]] = field(default_factory=list)
    out_runners: List[Dict[str, Any]] = field(default_factory=list)
    double_play: bool = False
    fielders_choice: bool = False
    error: Optional[str] = None
    sac_fly: bool = False
    result_override: Optional[str] = None
    description_suffix: Optional[str] = None


def _empty_bases() -> Dict[str, Any]:
    return {'first': None, 'second': None, 'third': None}


def _runner_speed(runner: Any, default: float = 65.0) -> float:
    return _runner_speed_impl(runner, default)


def _throw_time_to_base(
    batted_ball: Optional[Dict[str, Any]],
    target_base: str,
    defense: Any,
    *,
    from_contact: bool = True,
) -> float:
    """Compatibility wrapper around the trace-aware throw timing helper."""
    estimated = _throw_time_to_base_impl(
        batted_ball, target_base, defense, from_contact=from_contact
    )
    return float(estimated) if estimated is not None else 99.0


def _lookup_decision_intent(
    decision: Any,
    runner_decisions: Optional[Mapping[str, Any]],
) -> RunnerIntent:
    if not runner_decisions:
        return normalize_intent(decision.auto_intent)
    value = None
    found = False
    keys = (
        decision.decision_id,
        decision.from_base,
        decision.runner_id,
        str(decision.runner_id) if decision.runner_id is not None else None,
        decision.runner_name,
    )
    for key in keys:
        if key is not None and key in runner_decisions:
            value = runner_decisions[key]
            found = True
            break
    if not found:
        return normalize_intent(decision.auto_intent)
    intent = validate_intent_for_decision(decision, value)
    if intent is RunnerIntent.AUTO:
        return normalize_intent(decision.auto_intent)
    return intent


def _event(
    runner: Any,
    start_base: Optional[str],
    end_base: Optional[str],
    reason: str,
    *,
    safe: bool = True,
) -> Dict[str, Any]:
    runner_obj = coerce_runner(runner)
    if runner_obj is not None:
        runner_id = runner_obj.id
        runner_name = runner_obj.name
    elif isinstance(runner, dict):
        runner_id = runner.get('id')
        runner_name = runner.get('name')
    else:
        runner_id = getattr(runner, 'id', None)
        runner_name = getattr(runner, 'name', None)
    return {
        'runner_id': runner_id,
        'runner_name': runner_name,
        'start_base': start_base,
        'end_base': end_base,
        'reason': reason,
        'safe': safe,
    }


def _resolve_hit(
    bases: Dict[str, Any],
    batter_summary: Any,
    result: str,
    *,
    batted_ball: Optional[Dict[str, Any]],
    defense: Any,
    batting_aggression: float,
    outs: int = 0,
    inning: int = 1,
    score_diff: int = 0,
    runner_decisions: Optional[Mapping[str, Any]] = None,
    rng: Any = None,
) -> BaserunningResult:
    bases_taken = HIT_BASES[result]
    batter = coerce_runner(batter_summary) or Baserunner.from_player(None)
    bases_in = coerce_bases(bases)

    if result == 'HOME_RUN':
        existing = [bases_in.get(name) for name in ('third', 'second', 'first') if bases_in.get(name)]
        scorers = list(existing) + [batter]
        events = [
            _event(r, None, 'HOME', 'home_run')
            for r in existing
        ] + [_event(batter, None, 'HOME', 'home_run')]
        return BaserunningResult(
            bases=_empty_bases(),
            runs=len(scorers),
            rbi=len(scorers),
            outs_recorded=0,
            events=events,
            run_scorers=scorers,
        )

    new_bases = _empty_bases()
    occupied = set()
    runs = 0
    rbi = 0
    outs_recorded = 0
    scorers: List[Any] = []
    out_runners: List[Any] = []
    events: List[Dict[str, Any]] = []

    for start_idx in (3, 2, 1):
        start_base = BASE_NAMES[start_idx]
        runner = bases_in.get(start_base)
        if not runner:
            continue
        candidate = start_idx + bases_taken
        if candidate >= 4:
            runs += 1
            rbi += 1
            scorers.append(runner)
            events.append(_event(runner, start_base, 'HOME', 'hit_advance'))
            continue

        # Optional extra-base attempt beyond the baseline advancement.
        if isinstance(batted_ball, Mapping) and result in ('SINGLE', 'DOUBLE') and candidate < 4:
            opportunity = extra_base_opportunity(result, start_idx)
            if opportunity is not None and hard_extra_base_gate(batted_ball, result):
                target_idx, target_name = opportunity
                destination_free = target_idx == 4 or target_idx not in occupied
                if destination_free:
                    decision = build_runner_decision(
                        runner=runner,
                        from_base=start_base,
                        target_base=target_name,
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
                        intent = _lookup_decision_intent(decision, runner_decisions)
                        if intent is RunnerIntent.ADVANCE:
                            if destination_free:
                                if decision.margin_s >= 0.0:
                                    candidate = target_idx
                                    events.append(_event(runner, start_base, target_name, 'extra_base'))
                                else:
                                    outs_recorded += 1
                                    out_runners.append(runner)
                                    events.append(
                                        _event(
                                            runner,
                                            start_base,
                                            target_name,
                                            'out_attempting_extra',
                                            safe=False,
                                        )
                                    )
                                    continue
                            else:
                                if runner_decisions is not None:
                                    raise RunnerDecisionError(
                                        f"Target base {target_name} is occupied for {decision.decision_id}"
                                    )
                        elif intent is RunnerIntent.TAG_UP:
                            raise RunnerDecisionError(
                                f"TAG_UP is not valid for extra-base decision {decision.decision_id}"
                            )

        if candidate >= 4:
            runs += 1
            rbi += 1
            scorers.append(runner)
            events.append(_event(runner, start_base, 'HOME', 'hit_advance'))
        else:
            if candidate in occupied:
                # Defensive fallback: hold at the lead available base.
                candidate = max(1, candidate - 1)
                while candidate > 1 and candidate in occupied:
                    candidate -= 1
            dest_name = BASE_NAMES[candidate]
            new_bases[dest_name] = runner
            occupied.add(candidate)
            if not any(e.get('runner_id') == runner.id and e.get('safe') for e in events):
                events.append(_event(runner, start_base, dest_name, 'hit_advance'))

    if bases_taken >= 4:
        runs += 1
    else:
        batter_dest = BASE_NAMES[bases_taken]
        new_bases[batter_dest] = batter
        occupied.add(bases_taken)

    return BaserunningResult(
        bases=new_bases,
        runs=runs,
        rbi=rbi,
        outs_recorded=outs_recorded,
        events=events,
        run_scorers=scorers,
        out_runners=out_runners,
    )


def _is_caught_fly(result: str, batted_ball: Optional[Dict[str, Any]]) -> bool:
    return _is_caught_fly_impl(result, batted_ball)


def _resolve_caught_fly(
    bases: Dict[str, Any],
    batter_summary: Any,
    outs: int,
    batted_ball: Optional[Dict[str, Any]],
    defense: Any,
    batting_aggression: float,
    *,
    inning: int = 1,
    score_diff: int = 0,
    runner_decisions: Optional[Mapping[str, Any]] = None,
    rng: Any = None,
) -> BaserunningResult:
    batted = batted_ball if isinstance(batted_ball, dict) else {}
    batter = coerce_runner(batter_summary) or Baserunner.from_player(None)
    bases_in = coerce_bases(bases)
    new_bases = dict(bases_in)
    runs = 0
    rbi = 0
    outs_recorded = 1  # batter out
    scorers: List[Any] = []
    out_runners: List[Any] = []
    events: List[Dict[str, Any]] = [_event(batter, None, None, 'batter_out', safe=False)]
    sac_fly = False

    third = bases_in.get('third')
    if third and int(outs or 0) < 2 and hard_tag_up_gate(batted, 'third', outs=outs):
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
            intent = _lookup_decision_intent(decision, runner_decisions)
            if intent is RunnerIntent.TAG_UP:
                if decision.margin_s >= 0.0:
                    runs += 1
                    rbi += 1
                    sac_fly = True
                    scorers.append(third)
                    new_bases['third'] = None
                    events.append(_event(third, 'third', 'HOME', 'tag_up'))
                else:
                    outs_recorded += 1
                    out_runners.append(third)
                    new_bases['third'] = None
                    events.append(_event(third, 'third', 'HOME', 'tag_up_out', safe=False))
            elif intent is RunnerIntent.ADVANCE:
                raise RunnerDecisionError(
                    f"ADVANCE is not valid for tag-up decision {decision.decision_id}"
                )
            else:
                events.append(_event(third, 'third', 'third', 'tag_up_held'))

    second = bases_in.get('second')
    if (
        second
        and int(outs or 0) < 2
        and new_bases.get('third') is None
        and hard_tag_up_gate(
            batted,
            'second',
            outs=outs,
            third_occupied=new_bases.get('third') is not None,
        )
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
            intent = _lookup_decision_intent(decision, runner_decisions)
            if intent is RunnerIntent.TAG_UP:
                if new_bases.get('third') is not None:
                    if runner_decisions is not None:
                        raise RunnerDecisionError(
                            f"Target base third is occupied for {decision.decision_id}"
                        )
                elif decision.margin_s >= 0.0:
                    new_bases['third'] = second
                    new_bases['second'] = None
                    events.append(_event(second, 'second', 'third', 'tag_up'))
                else:
                    outs_recorded += 1
                    out_runners.append(second)
                    new_bases['second'] = None
                    events.append(_event(second, 'second', 'third', 'tag_up_out', safe=False))
            elif intent is RunnerIntent.ADVANCE:
                raise RunnerDecisionError(
                    f"ADVANCE is not valid for tag-up decision {decision.decision_id}"
                )
            else:
                events.append(_event(second, 'second', 'second', 'tag_up_held'))

    return BaserunningResult(
        bases=new_bases,
        runs=runs,
        rbi=rbi,
        outs_recorded=outs_recorded,
        events=events,
        run_scorers=scorers,
        out_runners=out_runners,
        sac_fly=sac_fly,
    )


def _resolve_walk_or_error(
    bases: Dict[str, Any],
    batter_summary: Dict[str, Any],
    kind: str,
    batted_ball: Optional[Dict[str, Any]],
) -> BaserunningResult:
    new_bases, runs = advance_on_walk(bases, batter_summary)
    scorers: List[Dict[str, Any]] = []
    if runs:
        third = bases.get('third')
        if third:
            scorers.append(third)
    events = []
    if runs:
        events.append(_event(scorers[0], 'third', 'HOME', 'walk_force' if kind == 'WALK' else 'error_force'))
    if kind == 'ERROR':
        err = None
        if isinstance(batted_ball, dict):
            err = batted_ball.get('error_type') or batted_ball.get('error')
        error = str(err or 'FIELDING_ERROR')
        return BaserunningResult(
            bases=new_bases,
            runs=runs,
            rbi=0,
            outs_recorded=0,
            events=events,
            run_scorers=scorers,
            error=error,
            result_override='ERROR',
            description_suffix='Error on the play.',
        )
    return BaserunningResult(
        bases=new_bases,
        runs=runs,
        rbi=runs,
        outs_recorded=0,
        events=events,
        run_scorers=scorers,
    )


def _resolve_fielder_choice(
    bases: Dict[str, Any],
    batter_summary: Dict[str, Any],
    outs: int,
) -> BaserunningResult:
    first = bases.get('first')
    second = bases.get('second')
    third = bases.get('third')
    new_bases = _empty_bases()
    new_bases['first'] = batter_summary
    out_runners: List[Dict[str, Any]] = []
    scorers: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    runs = 0

    # Batter reaches first; force chain advances. The out is recorded on the
    # nearest forced runner (first-base runner at second, or second at third).
    if first:
        out_runners.append(first)
        events.append(_event(first, 'first', 'second', 'force_out', safe=False))
        if second:
            new_bases['second'] = None
            if third:
                # Bases loaded: lead runner is forced home but the third-out
                # force suppresses the run.
                if outs + 1 < 3:
                    runs += 1
                    scorers.append(third)
                    events.append(_event(third, 'third', 'HOME', 'force_advance'))
                    new_bases['third'] = second
                    events.append(_event(second, 'second', 'third', 'force_advance'))
                else:
                    # Inning-ending force out: trailing forced runners hold.
                    new_bases['second'] = second
                    new_bases['third'] = third
                    events.append(_event(third, 'third', 'third', 'force_run_suppressed'))
            else:
                new_bases['third'] = second
                events.append(_event(second, 'second', 'third', 'force_advance'))
        elif third:
            new_bases['third'] = third
    elif second:
        out_runners.append(second)
        events.append(_event(second, 'second', 'third', 'force_out', safe=False))
        if third:
            new_bases['third'] = third
    elif third:
        out_runners.append(third)
        events.append(_event(third, 'third', 'second', 'force_out', safe=False))

    return BaserunningResult(
        bases=new_bases,
        runs=runs,
        rbi=runs,
        outs_recorded=1,
        events=events,
        run_scorers=scorers,
        out_runners=out_runners,
        fielders_choice=True,
        result_override='FIELDERS_CHOICE',
        description_suffix="Fielder's choice.",
    )


def _resolve_double_play(
    bases: Dict[str, Any],
    batter_summary: Dict[str, Any],
    outs: int = 0,
) -> BaserunningResult:
    first = bases.get('first')
    second = bases.get('second')
    third = bases.get('third')
    new_bases = _empty_bases()
    out_runners: List[Dict[str, Any]] = []
    scorers: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    runs = 0
    rbi = 0

    if first:
        out_runners.append(first)
        events.append(_event(first, 'first', 'second', 'double_play_force', safe=False))
        if second:
            if third:
                if int(outs) == 0:
                    runs += 1
                    rbi += 1
                    scorers.append(third)
                    events.append(_event(third, 'third', 'HOME', 'force_advance'))
                    new_bases['third'] = second
                    events.append(_event(second, 'second', 'third', 'force_advance'))
                else:
                    # The force out at second/third-out force suppresses the run;
                    # trailing forced runners return to their starting bases.
                    new_bases['second'] = second
                    new_bases['third'] = third
                    events.append(_event(third, 'third', 'third', 'force_run_suppressed'))
            else:
                new_bases['third'] = second
                events.append(_event(second, 'second', 'third', 'force_advance'))
        elif third:
            new_bases['third'] = third
    else:
        if second:
            new_bases['second'] = second
        if third:
            new_bases['third'] = third

    out_runners.append(batter_summary)
    events.append(_event(batter_summary, None, None, 'batter_out', safe=False))
    outs_recorded = 2 if first else 1
    return BaserunningResult(
        bases=new_bases,
        runs=runs,
        rbi=rbi,
        outs_recorded=outs_recorded,
        events=events,
        run_scorers=scorers,
        out_runners=out_runners,
        double_play=True,
        result_override='DOUBLE_PLAY',
        description_suffix='Double play.',
    )


def baserunning_result_from_simulation(
    simulation: Mapping[str, Any],
    bases: Dict[str, Any],
    batter_summary: Any,
) -> BaserunningResult:
    """Rebuilds a BaserunningResult from the deterministic play simulation."""
    bases_in = coerce_bases(bases or _empty_bases())
    batter = coerce_runner(batter_summary) or Baserunner.from_player(None)
    entries = list(simulation.get('runners') or [])

    pre_candidates = []
    for field_name in ('first', 'second', 'third'):
        runner = bases_in.get(field_name)
        if runner is not None:
            pre_candidates.append({'field': field_name, 'runner': runner, 'used': False})

    def _matched_runner(entry: Mapping[str, Any]) -> Baserunner:
        runner_id = entry.get('runner_id')
        if runner_id is not None:
            for candidate in pre_candidates:
                if not candidate['used'] and candidate['runner'].id == runner_id:
                    candidate['used'] = True
                    return candidate['runner']
        start_base = entry.get('start_base')
        if start_base in ('first', 'second', 'third'):
            for candidate in pre_candidates:
                if not candidate['used'] and candidate['field'] == start_base:
                    candidate['used'] = True
                    return candidate['runner']
        raw = {
            'id': runner_id if runner_id is not None else entry.get('key'),
            'name': entry.get('name') or 'Runner',
            'speed': entry.get('speed') if entry.get('speed') is not None else 65.0,
        }
        return Baserunner.from_dict(raw)

    objects_by_key: Dict[str, Baserunner] = {}
    for entry in entries:
        key = str(entry.get('key') or '')
        if entry.get('role') == 'BATTER_RUNNER':
            objects_by_key[key] = batter
        else:
            objects_by_key[key] = _matched_runner(entry)

    new_bases: Dict[str, Any] = _empty_bases()
    run_scorers: List[Any] = []
    out_runners: List[Any] = []
    for entry in entries:
        key = str(entry.get('key') or '')
        runner_obj = objects_by_key.get(key)
        if runner_obj is None:
            continue
        end_base = entry.get('end_base')
        is_out = bool(entry.get('is_out'))
        scored = bool(entry.get('scored'))
        safe = bool(entry.get('safe', not is_out))
        if is_out:
            out_runners.append(runner_obj)
        elif scored and safe:
            run_scorers.append(runner_obj)
        elif safe and end_base in ('first', 'second', 'third'):
            new_bases[end_base] = runner_obj

    raw_events = simulation.get('events')
    if isinstance(raw_events, Sequence) and raw_events:
        events = [dict(event) for event in raw_events if isinstance(event, Mapping)]
    else:
        events = []
        for entry in entries:
            key = str(entry.get('key') or '')
            runner_obj = objects_by_key.get(key)
            if runner_obj is None:
                continue
            is_out = bool(entry.get('is_out'))
            scored = bool(entry.get('scored'))
            is_batter = entry.get('role') == 'BATTER_RUNNER'
            start_base = entry.get('start_base')
            end_base = entry.get('end_base')
            if is_batter:
                if is_out:
                    ev_start, ev_end, ev_reason, ev_safe = None, None, 'batter_out', False
                else:
                    ev_start = 'HOME'
                    ev_end = end_base
                    ev_reason = entry.get('reason') or 'hit_advance'
                    ev_safe = True
            else:
                ev_start = start_base
                ev_end = end_base
                if is_out:
                    ev_reason = entry.get('out_reason') or 'out'
                    ev_safe = False
                elif scored:
                    ev_end = 'HOME'
                    ev_reason = entry.get('reason') or 'hit_advance'
                    ev_safe = True
                else:
                    ev_safe = True
                    ev_reason = 'held' if ev_start == ev_end else (entry.get('reason') or 'hit_advance')
            events.append(
                {
                    'runner_id': entry.get('runner_id'),
                    'runner_name': entry.get('name'),
                    'start_base': ev_start,
                    'end_base': ev_end,
                    'reason': ev_reason,
                    'safe': ev_safe,
                }
            )
    return BaserunningResult(
        bases=new_bases,
        runs=int(simulation.get('runs', 0) or 0),
        rbi=int(simulation.get('rbi', 0) or 0),
        outs_recorded=int(simulation.get('outs_recorded', 0) or 0),
        events=events,
        run_scorers=run_scorers,
        out_runners=out_runners,
        double_play=bool(simulation.get('double_play')),
        fielders_choice=bool(simulation.get('fielders_choice')),
        error=simulation.get('error'),
        sac_fly=bool(simulation.get('sac_fly')),
        result_override=simulation.get('result_override'),
        description_suffix=simulation.get('description_suffix'),
    )


def resolve_baserunning(
    bases: Dict[str, Any],
    batter_summary: Any,
    outs: int,
    result: str,
    *,
    batted_ball: Optional[Dict[str, Any]] = None,
    defense: Any = None,
    batting_aggression: float = 1.0,
    rng: Any = None,
    runner_decisions: Optional[Mapping[str, Any]] = None,
    inning: int = 1,
    score_diff: int = 0,
) -> BaserunningResult:
    """
    Resolves all runner movement for one play without mutating inputs.

    `batted_ball` may include throw telemetry (`throw`, `throw_times_s`) and
    fielder/landing info used for extra-base and tag-up decisions.
    """
    normalized = str(result or '').upper()
    bases_in = coerce_bases(bases or _empty_bases())
    batter = coerce_runner(batter_summary) or Baserunner.from_player(None)

    if normalized in HIT_BASES:
        return _resolve_hit(
            bases_in,
            batter,
            normalized,
            batted_ball=batted_ball,
            defense=defense,
            batting_aggression=batting_aggression,
            outs=int(outs or 0),
            inning=inning,
            score_diff=score_diff,
            runner_decisions=runner_decisions,
            rng=rng,
        )
    if normalized in ('WALK', 'BALL'):
        return _resolve_walk_or_error(bases_in, batter, 'WALK', batted_ball)
    if normalized == 'ERROR':
        return _resolve_walk_or_error(bases_in, batter, 'ERROR', batted_ball)
    if normalized == 'FIELDERS_CHOICE':
        return _resolve_fielder_choice(bases_in, batter, int(outs))
    if normalized == 'DOUBLE_PLAY':
        return _resolve_double_play(bases_in, batter, int(outs))
    if normalized == 'IN_PLAY_OUT':
        if _is_caught_fly(normalized, batted_ball):
            return _resolve_caught_fly(
                bases_in,
                batter,
                int(outs),
                batted_ball,
                defense,
                batting_aggression,
                inning=inning,
                score_diff=score_diff,
                runner_decisions=runner_decisions,
                rng=rng,
            )
        batted = batted_ball if isinstance(batted_ball, dict) else {}
        first = bases_in.get('first')
        fielder_id = str(batted.get('fielder_id') or '').upper()
        if batted.get('force_play') and first and int(outs) < 2 and fielder_id in ('SS', '2B', '3B'):
            runner_speed = _runner_speed(first)
            batter_speed = _runner_speed(batter)
            if (
                fielder_id in ('SS', '2B')
                and runner_speed <= 60.0
                and batter_speed <= 60.0
            ):
                return _resolve_double_play(bases_in, batter, int(outs))
            if runner_speed <= 80.0 or fielder_id == '3B':
                return _resolve_fielder_choice(bases_in, batter, int(outs))
        return BaserunningResult(
            bases=dict(bases_in),
            runs=0,
            rbi=0,
            outs_recorded=1,
            events=[_event(batter, None, None, 'batter_out', safe=False)],
        )
    return BaserunningResult(
        bases=dict(bases_in),
        runs=0,
        rbi=0,
        outs_recorded=0,
        events=[],
    )


def advance_on_hit(
    bases: Dict[str, Any], bases_taken: int, batter_summary: Dict[str, Any]
) -> Tuple[Dict[str, Any], int]:
    """
    Advances existing runners forward by ``bases_taken`` and places batter.
    Returns (new_bases, runs_scored).
    """
    runs = 0
    new_bases = {'first': None, 'second': None, 'third': None}

    order = ['third', 'second', 'first']
    base_map = {'first': 1, 'second': 2, 'third': 3}
    rev_map = {1: 'first', 2: 'second', 3: 'third'}

    for b_name in order:
        runner = bases.get(b_name)
        if runner:
            dest = base_map[b_name] + bases_taken
            if dest >= 4:
                runs += 1
            else:
                new_bases[rev_map[dest]] = runner

    if bases_taken >= 4:
        runs += 1
    elif bases_taken == 1:
        new_bases['first'] = batter_summary
    elif bases_taken == 2:
        new_bases['second'] = batter_summary
    elif bases_taken == 3:
        new_bases['third'] = batter_summary

    return new_bases, runs


def advance_on_walk(
    bases: Dict[str, Any], batter_summary: Dict[str, Any]
) -> Tuple[Dict[str, Any], int]:
    """
    Forces runners forward on a base on balls.
    Returns (new_bases, runs_scored).
    """
    runs = 0
    new_bases = dict(bases)
    b1 = bases.get('first')
    b2 = bases.get('second')
    b3 = bases.get('third')

    if b1 and b2 and b3:
        runs += 1
        new_bases['third'] = b2
        new_bases['second'] = b1
        new_bases['first'] = batter_summary
    elif b1 and b2:
        new_bases['third'] = b2
        new_bases['second'] = b1
        new_bases['first'] = batter_summary
    elif b1:
        new_bases['second'] = b1
        new_bases['first'] = batter_summary
    else:
        new_bases['first'] = batter_summary

    return new_bases, runs
