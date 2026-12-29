"""
Game State Mutation Logic.

Computes discrete state diffs (balls, strikes, outs, bases, score) from
resolved BatterActivity without in-place mutation of the engine state machine.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ...models.baserunner import Baserunner, coerce_bases, coerce_runner
from .base_running import (
    advance_on_hit,
    advance_on_walk,
    baserunning_result_from_simulation,
    resolve_baserunning,
)
from .batter_stats import BatterStatsTracker


@dataclass
class GameSnapshot:
    """Read-only snapshot of current engine game state."""

    balls: int
    strikes: int
    outs: int
    bases: Dict[str, Any]
    score: Dict[str, int]
    top_bottom: str
    inning: int
    game_over: bool = False


@dataclass
class StateDiff:
    """Discrete state diff describing the effect of a resolved pitch outcome."""

    balls: int
    strikes: int
    outs: int
    bases: Dict[str, Any]
    score_delta: Dict[str, int] = field(default_factory=dict)
    advance_batter: bool = False
    switch_half: bool = False
    game_over: bool = False
    pitch_result_override: Optional[str] = None
    description_override: Optional[str] = None
    baserunning: Optional[Dict[str, Any]] = None


def _compact_runner(runner: Any) -> Dict[str, Any]:
    runner_obj = coerce_runner(runner)
    if runner_obj is None:
        return {}
    return {'id': runner_obj.id, 'name': runner_obj.name}


def _baserunning_telemetry(result: Any) -> Dict[str, Any]:
    events = []
    for event in result.events:
        if not isinstance(event, dict):
            continue
        compact = {
            'runner_id': event.get('runner_id'),
            'start_base': event.get('start_base'),
            'end_base': event.get('end_base'),
            'reason': event.get('reason'),
            'safe': event.get('safe'),
        }
        events.append(compact)
    return {
        'runs': int(result.runs),
        'rbi': int(result.rbi),
        'outs_recorded': int(result.outs_recorded),
        'events': events,
        'run_scorers': [_compact_runner(r) for r in result.run_scorers],
        'out_runners': [_compact_runner(r) for r in result.out_runners],
        'double_play': bool(result.double_play),
        'fielders_choice': bool(result.fielders_choice),
        'error': result.error,
        'sac_fly': bool(result.sac_fly),
        'result_override': result.result_override,
    }


def apply_activity(
    snapshot: GameSnapshot,
    activity: Any,
    batter_summary: Any,
    batting_team: str,
    stats_tracker: BatterStatsTracker,
    baserunning_context: Optional[Dict[str, Any]] = None,
    runner_decisions: Optional[Dict[str, Any]] = None,
) -> StateDiff:
    """
    Computes a StateDiff from the current game snapshot and resolved batter activity.
    Updates batter box-score stats on stats_tracker.
    """
    balls = snapshot.balls
    strikes = snapshot.strikes
    outs = snapshot.outs
    bases = coerce_bases(snapshot.bases)
    batter_runner = coerce_runner(batter_summary) or Baserunner.from_player(None)
    score_delta: Dict[str, int] = {}
    advance_batter = False
    pitch_result_override: Optional[str] = None
    description_override: Optional[str] = None
    telemetry: Optional[Dict[str, Any]] = None
    context_enabled = baserunning_context is not None
    context = baserunning_context or {}

    stats = stats_tracker.get_line(batter_runner)
    result = str(getattr(activity, 'pitch_result', '') or '').upper()
    raw_batted = getattr(activity, 'batted_ball', None)
    batted = raw_batted if isinstance(raw_batted, dict) else None
    effective_decisions = (
        runner_decisions
        if runner_decisions is not None
        else context.get('runner_decisions')
    )

    def _resolver(play_result: str):
        nonlocal bases, outs, telemetry, pitch_result_override, description_override
        simulation = batted.get('play_simulation') if isinstance(batted, dict) else None
        if isinstance(simulation, dict) and effective_decisions is None:
            res = baserunning_result_from_simulation(
                simulation,
                bases,
                batter_runner,
            )
        else:
            res = resolve_baserunning(
                bases,
                batter_runner,
                outs,
                play_result,
                batted_ball=batted,
                defense=context.get('defense'),
                batting_aggression=float(context.get('batting_aggression', 1.0) or 1.0),
                rng=context.get('rng'),
                runner_decisions=effective_decisions,
                inning=int(context.get('inning', 1) or 1),
                score_diff=int(context.get('score_diff', 0) or 0),
            )
        bases = res.bases
        outs += int(res.outs_recorded)
        telemetry = _baserunning_telemetry(res)
        for scorer in res.run_scorers:
            scorer_line = stats_tracker.get_line(scorer)
            scorer_line['runs'] = int(scorer_line.get('runs', 0)) + 1
        if res.result_override:
            pitch_result_override = res.result_override
        if res.description_suffix:
            base_desc = str(getattr(activity, 'description', '') or '').strip()
            description_override = (base_desc + ' ' + res.description_suffix).strip()
        return res

    if result == 'BALL':
        balls += 1
        if balls == 4:
            if context_enabled:
                res = _resolver('WALK')
                runs = res.runs
                stats['rbis'] += res.rbi
            else:
                bases, runs = advance_on_walk(bases, batter_runner)
                if runs:
                    stats['rbis'] += runs
            if runs:
                score_delta[batting_team] = score_delta.get(batting_team, 0) + runs
            balls = 0
            strikes = 0
            advance_batter = True

    elif result in ('CALLED_STRIKE', 'SWINGING_STRIKE'):
        strikes += 1
        if strikes == 3:
            stats['at_bats'] += 1
            outs += 1
            balls = 0
            strikes = 0
            advance_batter = True

    elif result == 'FOUL':
        if strikes < 2:
            strikes += 1

    elif result == 'IN_PLAY_OUT':
        stats['at_bats'] += 1
        balls = 0
        strikes = 0
        advance_batter = True
        if context_enabled:
            res = _resolver('IN_PLAY_OUT')
            if res.double_play:
                stats['grounded_into_double_play'] = int(
                    stats.get('grounded_into_double_play', 0)
                ) + 1
            if res.sac_fly:
                stats['at_bats'] -= 1
            if res.rbi:
                stats['rbis'] += res.rbi
            if res.runs:
                score_delta[batting_team] = score_delta.get(batting_team, 0) + res.runs
            if res.outs_recorded == 0:
                outs += 1
        else:
            outs += 1
            if (
                outs < 3
                and bases.get('third') is not None
                and isinstance(batted, dict)
                and batted.get('fielder_id') in ('LF', 'CF', 'RF')
                and float(batted.get('launch_angle_deg', 0.0) or 0.0) >= 10.0
                and float(batted.get('distance_ft', 0.0) or 0.0) >= 180.0
            ):
                bases['third'] = None
                score_delta[batting_team] = score_delta.get(batting_team, 0) + 1
                stats['rbis'] += 1
                stats['at_bats'] -= 1

    elif result in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN'):
        stats['at_bats'] += 1
        stats['hits'] += 1
        if result == 'HOME_RUN':
            stats['home_runs'] += 1

        if context_enabled:
            res = _resolver(result)
            if res.rbi:
                stats['rbis'] += res.rbi
            if res.runs:
                score_delta[batting_team] = score_delta.get(batting_team, 0) + res.runs
        else:
            bases_taken = {
                'SINGLE': 1,
                'DOUBLE': 2,
                'TRIPLE': 3,
                'HOME_RUN': 4,
            }[result]
            bases, runs = advance_on_hit(bases, bases_taken, batter_runner)
            if runs:
                score_delta[batting_team] = score_delta.get(batting_team, 0) + runs
                stats['rbis'] += runs
        balls = 0
        strikes = 0
        advance_batter = True

    elif result in ('FIELDERS_CHOICE', 'DOUBLE_PLAY', 'ERROR'):
        stats['at_bats'] += 1
        if result == 'DOUBLE_PLAY':
            stats['grounded_into_double_play'] = int(
                stats.get('grounded_into_double_play', 0)
            ) + 1
        res = _resolver(result)
        if res.rbi:
            stats['rbis'] += res.rbi
        if res.runs:
            score_delta[batting_team] = score_delta.get(batting_team, 0) + res.runs
        balls = 0
        strikes = 0
        advance_batter = True

    switch_half = outs >= 3

    return StateDiff(
        balls=balls,
        strikes=strikes,
        outs=outs,
        bases=bases,
        score_delta=score_delta,
        advance_batter=advance_batter,
        switch_half=switch_half,
        game_over=snapshot.game_over,
        pitch_result_override=pitch_result_override,
        description_override=description_override,
        baserunning=telemetry,
    )
