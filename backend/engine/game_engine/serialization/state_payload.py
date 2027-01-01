"""
Game State Payload Serialization.

Serializes the authoritative engine game state into the standard frontend JSON payload.
"""

import math

from ..state_version import RULES_VERSION
from typing import Any, Dict

from backend.engine.batting_engine import (
    BatterInstanceManager,
    normalize_traits,
)
from ...models.baserunner import coerce_runner
from .arsenal_payload import build_arsenal_payload


def _serialize_bases(bases: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {'first': None, 'second': None, 'third': None}
    if not isinstance(bases, dict):
        return payload
    for base in ('first', 'second', 'third'):
        runner = bases.get(base)
        if runner is None:
            continue
        runner_obj = coerce_runner(runner)
        if runner_obj is not None:
            payload[base] = runner_obj.to_dict()
        elif isinstance(runner, dict):
            payload[base] = dict(runner)
        else:
            payload[base] = runner
    return payload


def _compute_win_probability(engine: Any) -> float:
    """Computes home-team win probability from score, inning, half, outs, and runners."""
    home_score = int(engine.score.get(engine.home_name, 0))
    away_score = int(engine.score.get(engine.away_name, 0))
    if getattr(engine, 'game_over', False):
        if home_score > away_score:
            return 1.0
        if away_score > home_score:
            return 0.0
        return 0.5

    run_diff = home_score - away_score
    inning = max(1, int(getattr(engine, 'inning', 1) or 1))
    leverage = 0.35 + 0.08 * min(inning, 9)

    outs = max(0, min(3, int(getattr(engine, 'outs', 0) or 0)))
    bases = getattr(engine, 'bases', {}) or {}
    base_pressure = (
        (0.12 if bases.get('first') else 0.0)
        + (0.20 if bases.get('second') else 0.0)
        + (0.28 if bases.get('third') else 0.0)
    ) * ((3.0 - outs) / 3.0)

    is_bottom = str(getattr(engine, 'top_bottom', 'TOP') or 'TOP').upper() == 'BOT'
    half_adj = base_pressure if is_bottom else -base_pressure
    logit = run_diff * leverage + half_adj
    prob = 1.0 / (1.0 + math.exp(-max(-10.0, min(10.0, logit))))
    return round(max(0.01, min(0.99, prob)), 3)


def _build_box_score(engine: Any, away_name: str, home_name: str) -> Dict[str, Any]:
    """Serializes team batting/pitching box-score lines from engine trackers."""
    tracker = getattr(engine, '_stats_tracker', None)

    def _meta(player: Any, team_name: str) -> Dict[str, Any]:
        base = getattr(player, 'batter', player)
        jersey = getattr(base, 'number', getattr(base, 'jersey_number', 99))
        return {
            'id': int(getattr(base, 'id', 0) or 0),
            'name': getattr(base, 'name', 'Player') or 'Player',
            'jersey_number': int(jersey) if str(jersey).isdigit() else 99,
            'position': getattr(base, 'position', '') or '',
            'team': team_name,
        }

    def _batter_lines(lineup_key: str, team_name: str) -> list:
        raw_lineup = getattr(engine, lineup_key, None)
        if not isinstance(raw_lineup, (list, tuple)):
            return []
        lines = []
        for idx, batter in enumerate(raw_lineup):
            if batter is None:
                continue
            meta = _meta(batter, team_name)
            stats: Dict[str, Any] = {}
            if tracker is not None and isinstance(getattr(tracker, '_stats', None), dict):
                try:
                    stats_map = tracker.all_stats()
                    if isinstance(stats_map, dict):
                        key = tracker.stats_key(batter)
                        raw_line = stats_map.get(key, {})
                        if isinstance(raw_line, dict):
                            stats = dict(raw_line)
                except Exception:
                    stats = {}
            lines.append({
                'batting_order': idx + 1,
                **meta,
                'at_bats': int(stats.get('at_bats', 0) or 0),
                'hits': int(stats.get('hits', 0) or 0),
                'rbis': int(stats.get('rbis', 0) or 0),
                'home_runs': int(stats.get('home_runs', 0) or 0),
                'runs': int(stats.get('runs', 0) or 0),
                'grounded_into_double_play': int(
                    stats.get('grounded_into_double_play', 0) or 0
                ),
            })
        return lines

    def _pitcher_lines(pitcher_attr: str, team_name: str) -> list:
        pitcher = getattr(engine, pitcher_attr, None)
        if pitcher is None:
            return []
        stats: Dict[str, Any] = {}
        pitcher_map = getattr(engine, '_pitcher_stats', None)
        if isinstance(pitcher_map, dict):
            stats_key = None
            if tracker is not None and hasattr(tracker, 'stats_key'):
                try:
                    stats_key = tracker.stats_key(getattr(pitcher, 'pitcher', pitcher))
                except Exception:
                    stats_key = None
            raw_stats = pitcher_map.get(stats_key, {}) if stats_key else {}
            if isinstance(raw_stats, dict):
                stats = dict(raw_stats)
        elif hasattr(engine, 'get_pitcher_stats') and not isinstance(engine, type(None)):
            try:
                stats = dict(engine.get_pitcher_stats(pitcher))
            except Exception:
                stats = {}
        meta = _meta(pitcher, team_name)
        return [{
            **meta,
            'pitches_thrown': int(
                (getattr(engine, 'pitch_count_away', 0) if pitcher_attr.startswith('away') else getattr(engine, 'pitch_count_home', 0)) or 0
            ),
            'strikeouts': int(stats.get('strikeouts', 0) or 0),
            'walks': int(stats.get('walks', 0) or 0),
            'hits_allowed': int(stats.get('hits_allowed', 0) or 0),
            'runs_allowed': int(stats.get('runs_allowed', 0) or 0),
        }]

    away_batters = _batter_lines('away_lineup', away_name)
    home_batters = _batter_lines('home_lineup', home_name)
    score = getattr(engine, 'score', {}) or {}
    return {
        'away': {
            'team_name': away_name,
            'runs': int(score.get(away_name, 0) or 0),
            'hits': sum(line['hits'] for line in away_batters),
            'batters': away_batters,
            'pitchers': _pitcher_lines('away_pitcher', away_name),
        },
        'home': {
            'team_name': home_name,
            'runs': int(score.get(home_name, 0) or 0),
            'hits': sum(line['hits'] for line in home_batters),
            'batters': home_batters,
            'pitchers': _pitcher_lines('home_pitcher', home_name),
        },
    }


def build_state_payload(engine: Any) -> Dict[str, Any]:
    """
    Constructs the authoritative client payload representing the current game state,
    including lineups, score, base runners, count, and pitcher/batter snapshots.
    """
    cur_p = engine.current_pitcher_obj() if hasattr(engine, 'current_pitcher_obj') else None
    cur_b = engine.current_batter_obj() if hasattr(engine, 'current_batter_obj') else None

    p_name = getattr(cur_p, 'name', 'Pitcher') if cur_p else 'Pitcher'
    p_num = getattr(cur_p, 'number', 26) if cur_p else 26
    p_pos = getattr(cur_p, 'position', 'SP') if cur_p else 'SP'
    p_team = engine.home_name if engine.top_bottom == 'TOP' else engine.away_name

    b_name = getattr(cur_b, 'name', 'Batter') if cur_b else 'Batter'
    b_num = getattr(cur_b, 'number', 99) if cur_b else 99
    b_pos = getattr(cur_b, 'position', 'RF') if cur_b else 'RF'
    b_team = engine.away_name if engine.top_bottom == 'TOP' else engine.home_name

    pitch_count = (
        engine.pitch_count_home if engine.top_bottom == 'TOP' else engine.pitch_count_away
    )
    pitcher_hand = (
        (
            'L'
            if str(getattr(cur_p, 'handedness', 'R') or 'R').upper().startswith('L')
            else 'R'
        )
        if cur_p
        else 'R'
    )
    batter_ratings = BatterInstanceManager.get_adjusted_ratings(
        cur_b,
        balls=engine.balls,
        strikes=engine.strikes,
        pitcher_hand=pitcher_hand,
    )

    if hasattr(engine, '_stats_tracker') and engine._stats_tracker is not None:
        batter_line = dict(engine._stats_tracker.get_line(cur_b))
    elif hasattr(engine, '_batter_game_stats'):
        stats_key = (
            engine._batter_stats_key(cur_b)
            if hasattr(engine, '_batter_stats_key')
            else f"{getattr(cur_b, 'id', 0)}:{getattr(cur_b, 'name', '')}"
        )
        batter_line = dict(
            engine._batter_game_stats.get(
                stats_key,
                {'at_bats': 0, 'hits': 0, 'rbis': 0, 'home_runs': 0},
            )
        )
    else:
        batter_line = {'at_bats': 0, 'hits': 0, 'rbis': 0, 'home_runs': 0}

    cur_pitcher_state = (
        engine.current_pitcher_state()
        if hasattr(engine, 'current_pitcher_state')
        else None
    )

    break_rating = (
        cur_p.get_rating('break_rating', 99)
        if hasattr(cur_p, 'get_rating')
        else getattr(cur_p, 'break_rating', 99)
    )
    velocity_rating = (
        cur_p.get_rating('velocity_rating', 98)
        if hasattr(cur_p, 'get_rating')
        else getattr(cur_p, 'velocity_rating', 98)
    )
    arm_strength = (
        cur_p.get_rating('arm_strength', 97)
        if hasattr(cur_p, 'get_rating')
        else getattr(cur_p, 'arm_strength', 97)
    )
    control = (
        cur_p.get_rating('control', 68)
        if hasattr(cur_p, 'get_rating')
        else getattr(cur_p, 'control', 68)
    )

    pitcher_stats = (
        engine.get_pitcher_stats(cur_p)
        if hasattr(engine, 'get_pitcher_stats')
        else {'strikeouts': 0, 'walks': 0, 'hits_allowed': 0, 'runs_allowed': 0}
    )

    payload = {
        'inning': engine.inning,
        'top_bottom': engine.top_bottom,
        'outs': engine.outs,
        'balls': engine.balls,
        'strikes': engine.strikes,
        'score': {
            'home': engine.score.get(engine.home_name, 0),
            'away': engine.score.get(engine.away_name, 0),
        },
        'bases': _serialize_bases(engine.bases),
        'current_batter': {
            'id': getattr(cur_b, 'id', 201) if cur_b else 201,
            'name': b_name,
            'jersey_number': int(b_num) if str(b_num).isdigit() else 99,
            'position': b_pos,
            'team': b_team,
            'handedness': getattr(cur_b, 'handedness', 'R') if cur_b else 'R',
            'speed': round(float(batter_ratings.speed), 1),
            'power': int(round(batter_ratings.power)),
            'contact': int(round(batter_ratings.contact)),
            'vision': int(round(batter_ratings.vision)),
            'traits': normalize_traits(cur_b),
            'sz_bot': round(float(batter_ratings.sz_bot), 3),
            'sz_top': round(float(batter_ratings.sz_top), 3),
            'zone_xwoba': {k: round(v, 3) for k, v in batter_ratings.zone_xwoba.items()},
            'stats': batter_line,
        },
        'current_pitcher': {
            'id': getattr(cur_p, 'id', 101) if cur_p else 101,
            'name': p_name,
            'jersey_number': int(p_num) if str(p_num).isdigit() else 26,
            'position': p_pos,
            'team': p_team,
            'throws': pitcher_hand,
            'stamina': float(getattr(cur_p, 'stamina', 75.0) if cur_p else 75.0),
            'composure': float(getattr(cur_p, 'composure', 75.0) if cur_p else 75.0),
            'consistency': float(
                getattr(cur_p, 'consistency', getattr(cur_p, 'release_consistency', 80.0))
                if cur_p
                else 80.0
            ),
            'release_consistency': float(
                getattr(cur_p, 'consistency', getattr(cur_p, 'release_consistency', 80.0))
                if cur_p
                else 80.0
            ),
            'motion_bio': getattr(cur_p, 'motion_bio', None),
            'arm_slot': getattr(cur_p, 'arm_slot', 'THREE_QUARTERS') if cur_p else 'THREE_QUARTERS',
            'arm_slot_angle_deg': float(getattr(cur_p, 'arm_slot_angle_deg', 50.0) if cur_p else 50.0),
            'release_point_ft': dict(
                getattr(
                    cur_p,
                    'release_point_ft',
                    {
                        'x': -1.85 if pitcher_hand == 'R' else 1.85,
                        'y': 54.6,
                        'z': 5.9,
                    },
                )
            )
            if cur_p
            else {
                'x': -1.85 if pitcher_hand == 'R' else 1.85,
                'y': 54.6,
                'z': 5.9,
            },
            'break_rating': int(break_rating),
            'velocity_rating': int(velocity_rating),
            'arm_strength': int(arm_strength),
            'control': int(control),
            'arsenal': build_arsenal_payload(cur_p, active_state=cur_pitcher_state),
            'stats': {
                'pitches_thrown': pitch_count,
                'strikeouts': int(pitcher_stats.get('strikeouts', 0)),
                'walks': int(pitcher_stats.get('walks', 0)),
                'hits_allowed': int(pitcher_stats.get('hits_allowed', 0)),
                'runs_allowed': int(pitcher_stats.get('runs_allowed', 0)),
            },
        },
        'game_over': engine.game_over,
        'home_team': engine.home_name,
        'away_team': engine.away_name,
        'win_probability': _compute_win_probability(engine),
        'box_score': _build_box_score(engine, engine.away_name, engine.home_name),
        'state_revision': int(getattr(engine, 'state_revision', 0) or 0),
        'rules_version': RULES_VERSION,
    }

    control = getattr(engine, 'baserunning_control', None)
    if isinstance(control, dict):
        payload['baserunning_control'] = {
            'home': str(control.get('home', 'AUTO')).upper(),
            'away': str(control.get('away', 'AUTO')).upper(),
        }
    elif hasattr(engine, 'get_baserunning_control'):
        try:
            control = engine.get_baserunning_control()
            if isinstance(control, dict):
                payload['baserunning_control'] = {
                    'home': str(control.get('home', 'AUTO')).upper(),
                    'away': str(control.get('away', 'AUTO')).upper(),
                }
        except Exception:
            pass

    strategies_by_team = getattr(engine, '_strategies_by_team', None)
    if isinstance(strategies_by_team, dict):
        payload['team_strategies'] = {
            name: strat.to_dict() if hasattr(strat, 'to_dict') else strat
            for name, strat in strategies_by_team.items()
        }

    if hasattr(engine, 'get_active_defense') and callable(engine.get_active_defense):
        active_defense = engine.get_active_defense()
        if active_defense is not None:
            payload['active_defense'] = (
                active_defense.to_dict()
                if hasattr(active_defense, 'to_dict')
                else active_defense
            )

    if hasattr(engine, 'calculate_strategy_and_intent'):
        payload['strategy_intent'] = engine.calculate_strategy_and_intent(payload)

    return payload

