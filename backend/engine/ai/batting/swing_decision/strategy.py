"""
MLB Statcast Batter Swing-Decision Model.

Evaluates whether a batter swings at a realized pitch using an interpretable
log-odds model. Inputs include zone location, count leverage, batter
vision/discipline, hot/cold zone damage, pitch type and quality, pitcher stuff,
the current at-bat pitch sequence, situation, and the selected approach mode.

The model is deterministic given an injected RNG and never mutates game state.
"""

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from backend.engine.batting_engine.batter_info import InGameBatterRatings

_CONFIG_PATH = Path(__file__).with_name('swing_model_config.json')
with _CONFIG_PATH.open(encoding='utf-8') as _config_file:
    MODEL_CONFIG: Dict[str, Any] = json.load(_config_file)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def _number(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _extract_override_approach(manager_override: Optional[Any]) -> Optional[str]:
    """Extracts a valid batter_approach from a ManagerOverrides instance or dict."""
    if manager_override is None:
        return None
    raw = (
        manager_override.get('batter_approach')
        if isinstance(manager_override, dict)
        else getattr(manager_override, 'batter_approach', None)
    )
    if raw is None:
        return None
    cleaned = str(raw).strip().upper()
    if cleaned not in ('AUTO', 'AGGRESSIVE', 'PATIENT', 'CONTACT'):
        return None
    return cleaned


def _compute_team_flow_logit(
    team_strategy: Optional[Any],
    flow_state: Optional[Any],
    score_diff: int = 0,
    *,
    zone_class: str = 'shadow_ball',
    config: Optional[Dict[str, Any]] = None,
) -> Optional[float]:
    """Computes clamped team-strategy and game-flow swing logit offset, or None if inactive."""
    if team_strategy is None and flow_state is None:
        return None

    team_flow_cfg = (config or MODEL_CONFIG)['team_flow']
    patience_weights = team_flow_cfg['patience_zone_weight']

    logit_delta = 0.0
    if team_strategy is not None:
        analytics = getattr(team_strategy, 'analytics', None)
        if analytics is not None:
            patience = _number(getattr(analytics, 'plate_patience_logit', 0.0), 0.0)
            if patience < 0.0:
                patience *= float(patience_weights.get(zone_class, 1.0))
            logit_delta += patience

    if flow_state is not None:
        from backend.engine.game_engine.game_logic.game_flow import FLOW_TRIGGER_EFFECTS

        for trigger in getattr(flow_state, 'active_triggers', ()) or ():
            effect = FLOW_TRIGGER_EFFECTS.get(trigger, {})
            logit_delta += _number(effect.get('batter_aggression_logit', 0.0), 0.0)

    if score_diff:
        effective_score_diff = int(score_diff)
    elif flow_state is not None:
        effective_score_diff = int(getattr(flow_state, 'score_diff', 0) or 0)
    else:
        effective_score_diff = 0
    if effective_score_diff < 0:
        manager = getattr(team_strategy, 'manager', None) if team_strategy is not None else None
        aggression_when_behind = (
            _number(getattr(manager, 'aggression_when_behind', 1.0), 1.0)
            if manager is not None
            else 1.0
        )
        is_late_close = bool(getattr(flow_state, 'is_late_close', False)) if flow_state is not None else False
        nudge_base = float(
            team_flow_cfg['behind_nudge_late_close']
            if is_late_close
            else team_flow_cfg['behind_nudge_default']
        )
        logit_delta += nudge_base * aggression_when_behind

    return _clamp(logit_delta, float(team_flow_cfg['clamp_min']), float(team_flow_cfg['clamp_max']))


def _z_score(value: float, cfg: Dict[str, Any]) -> float:
    return _clamp(
        (value - float(cfg['center'])) / float(cfg['scale']),
        -float(cfg['clamp']),
        float(cfg['clamp']),
    )


def _directional(entry: Dict[str, Any], strike: bool) -> float:
    return float(entry['strike'] if strike else entry['ball'])


def _count_and_two_strike_factors(
    count_key: str,
    strikes: int,
    zone_class: str,
    base_logit: float,
    config: Dict[str, Any],
) -> Tuple[float, float]:
    if count_key == '3-0':
        count_factor = float(config['three_ball_no_strike'][zone_class]) - base_logit
    elif count_key == '0-0' and 'first_pitch' in config:
        count_factor = float(config['first_pitch'][zone_class]) - base_logit
    elif strikes == 2:
        count_factor = float(config['two_strike']['general'])
    else:
        count_factor = float(config['count_logit'].get(count_key, 0.0))

    two_strike_factor = 0.0
    if strikes == 2:
        if zone_class in ('heart', 'shadow_strike'):
            two_strike_factor = float(config['two_strike']['in_zone'])
        elif zone_class == 'shadow_ball':
            two_strike_factor = float(config['two_strike']['shadow_ball'])
        elif zone_class == 'chase':
            two_strike_factor = float(config['two_strike']['chase'])
        else:
            two_strike_factor = float(config['two_strike']['waste'])

    return count_factor, two_strike_factor


def _discipline_factor(vision: Any, strike: bool, config: Dict[str, Any]) -> float:
    discipline_cfg = config['discipline']
    z = _z_score(_number(vision, float(discipline_cfg['center'])), discipline_cfg)
    return _directional(discipline_cfg, strike) * z


def _hot_cold_factor(
    zone_xwoba: Dict[str, float],
    zone_name: str,
    strike: bool,
    config: Dict[str, Any],
) -> float:
    hot_cold_cfg = config['hot_cold']
    center = float(hot_cold_cfg['center'])
    raw_xwoba = None if zone_xwoba is None else zone_xwoba.get(zone_name)
    xwoba = center if raw_xwoba is None else _number(raw_xwoba, center)
    return _directional(hot_cold_cfg, strike) * _z_score(xwoba, hot_cold_cfg)


def _pitch_factors(
    info: Dict[str, Any],
    strikes: int,
    pitcher_ratings: Optional[Dict[str, Any]],
    config: Dict[str, Any],
) -> Dict[str, float]:
    strike = info['is_strike']
    category = info['pitch_category']
    pitch_type_cfg = config['pitch_type'].get(category, config['pitch_type']['Fastball'])
    pitch_type_factor = _directional(pitch_type_cfg, strike)
    if strikes == 2 and not strike:
        pitch_type_factor += float(pitch_type_cfg['two_strike_ball'])

    velocity_cfg = config['velocity']
    velocity_factor = _directional(velocity_cfg, strike) * _z_score(info['velocity'], velocity_cfg)

    movement_cfg = config['movement']
    movement = info['horizontal_break'] + info['vertical_break']
    movement_factor = _directional(movement_cfg, strike) * _z_score(movement, movement_cfg)

    pitcher_stuff_factor = 0.0
    if not strike and category in ('Breaking', 'OffSpeed'):
        ratings_source = pitcher_ratings or info['pitcher_ratings'] or {}
        stuff_cfg = config['pitcher_stuff']
        effective_break = _number(ratings_source.get('effective_break'), float(stuff_cfg['center']))
        pitcher_stuff_factor = float(stuff_cfg['ball']) * _z_score(effective_break, stuff_cfg)

    return {
        'pitch_type': pitch_type_factor,
        'velocity': velocity_factor,
        'movement': movement_factor,
        'pitcher_stuff': pitcher_stuff_factor,
    }


def _sequence_factor(
    sequence: Sequence[Dict[str, Any]],
    category: str,
    zone_name: str,
    zone_class: str,
    strike: bool,
    config: Dict[str, Any],
) -> float:
    sequence_cfg = config['sequence']
    if not sequence:
        return 0.0

    factor = 0.0
    last = sequence[-1] or {}
    last_category = str(last.get('pitch_category') or last.get('pitchCategory') or 'Fastball')
    if last_category == category:
        factor += _directional(sequence_cfg['same_type'], strike)

    prior_breaking = sum(
        1
        for pitch in sequence
        if str(pitch.get('pitch_category') or pitch.get('pitchCategory')) == 'Breaking'
    )
    if category in ('Breaking', 'OffSpeed') and prior_breaking:
        entry = sequence_cfg['prior_breaking']
        factor += min(prior_breaking, int(entry['max_count'])) * _directional(entry, strike)

    consecutive = 0
    for pitch in reversed(sequence):
        pitch_category = str(pitch.get('pitch_category') or pitch.get('pitchCategory') or 'Fastball')
        if pitch_category != category:
            break
        consecutive += 1
    if consecutive >= 2:
        factor += _directional(sequence_cfg['consecutive_same_type'], strike)

    cs_cfg = sequence_cfg.get('consecutive_strikes')
    if cs_cfg:
        strike_streak = 0
        for pitch in reversed(sequence):
            if pitch.get('is_strike') is True:
                strike_streak += 1
            else:
                break
        min_count = int(cs_cfg['min_count'])
        if strike_streak >= min_count:
            steps = min(strike_streak, int(cs_cfg['max_count'])) - min_count + 1
            factor += steps * _directional(cs_cfg, strike)
            if zone_class == 'heart' and strike:
                factor += steps * float(cs_cfg['heart_bonus'])

    sl_cfg = sequence_cfg.get('same_location')
    if sl_cfg and zone_name:
        normalized_zone = str(zone_name).strip().lower()
        same_loc_streak = 0
        for pitch in reversed(sequence):
            prior_zone = pitch.get('zone_name') or pitch.get('target_zone')
            if prior_zone and str(prior_zone).strip().lower() == normalized_zone:
                same_loc_streak += 1
            else:
                break
        if same_loc_streak >= 1:
            loc_boost = _directional(sl_cfg, strike)
            if zone_class == 'heart' and strike:
                loc_boost += float(sl_cfg['heart_bonus'])
            if same_loc_streak >= 2:
                loc_boost *= float(sl_cfg['repeat_multiplier'])
            factor += loc_boost

    last_result = str(last.get('result') or '').upper()
    result_entry = sequence_cfg['last_result'].get(last_result)
    if result_entry:
        factor += _directional(result_entry, strike)

    return _clamp(factor, -float(sequence_cfg['max_abs']), float(sequence_cfg['max_abs']))


def _situation_factor(
    runners: Sequence[bool],
    outs: int,
    score_diff: int,
    inning: int,
    strike: bool,
    config: Dict[str, Any],
) -> float:
    situation_cfg = config['situation']
    factor = 0.0
    runner_list = list(runners or ())
    runner_on_third = bool(runner_list[2]) if len(runner_list) > 2 else False
    if runner_on_third and outs < 2:
        factor += _directional(situation_cfg['runner_on_third_lt2'], strike)
    if int(outs) == 2:
        factor += _directional(situation_cfg['two_outs'], strike)
    diff = abs(int(score_diff or 0))
    if diff <= 2 and int(inning) >= 7:
        factor += _directional(situation_cfg['close_late'], strike)
    if diff >= 5:
        factor += _directional(situation_cfg['blowout'], strike)
    return _clamp(factor, -float(situation_cfg['max_abs']), float(situation_cfg['max_abs']))


def _approach_factor(
    approach_mode: str,
    manager_override: Optional[Any],
    zone_class: str,
    strike: bool,
    config: Dict[str, Any],
) -> float:
    approach_cfg = config['approach']
    effective_approach = _extract_override_approach(manager_override) or approach_mode
    mode = str(effective_approach or 'AUTO').upper()
    entry = approach_cfg.get(mode, approach_cfg['AUTO'])
    factor = float(entry['overall']) + _directional(entry, strike)
    if zone_class == 'waste':
        factor += float(entry['waste'])
    return _clamp(factor, -float(approach_cfg['max_abs']), float(approach_cfg['max_abs']))


@dataclass(frozen=True)
class SwingEvaluation:
    """A single swing/take decision with its log-odds contribution breakdown."""

    will_swing: bool
    probability: float
    base_logit: float
    factors: Dict[str, float]
    zone_class: str
    count_key: str
    model_version: str

    @property
    def logit(self) -> float:
        return self.base_logit + sum(self.factors.values())

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'will_swing': self.will_swing,
            'probability': round(self.probability, 4),
            'base_logit': round(self.base_logit, 4),
            'logit': round(self.logit, 4),
            'zone_class': self.zone_class,
            'count_key': self.count_key,
            'factors': {
                key: round(value, 4) for key, value in self.factors.items()
            },
        }


class BatterStrategy:
    """Decides swing vs. take for a single pitch."""

    def __init__(self, ratings: Any, rng: Optional[random.Random] = None):
        if isinstance(ratings, InGameBatterRatings):
            self.ratings = ratings
        else:
            from backend.engine.batting_engine.batter_info import BatterInstanceManager

            self.ratings = BatterInstanceManager.get_adjusted_ratings(ratings)
        self.rng = rng or random

    @staticmethod
    def _zone_class(zone_category: str, is_strike: bool) -> str:
        # strings are shared data in 5 other places
        category = str(zone_category or 'SHADOW').upper()
        if category == 'HEART':
            return 'heart'
        if category == 'SHADOW':
            return 'shadow_strike' if is_strike else 'shadow_ball'
        if category == 'CHASE':
            return 'chase'
        return 'waste'

    @staticmethod
    def _count_key(balls: int, strikes: int) -> str:
        return f'{int(balls)}-{int(strikes)}'

    def _normalize_pitch(
        self,
        delivery: Any,
        actual_zone_name: Optional[str],
        is_strike: Optional[bool],
    ) -> Dict[str, Any]:
        if isinstance(delivery, dict):
            pitch = delivery
            zone_category = str(pitch.get('realized_zone_cat', 'SHADOW')).upper()
            strike = bool(pitch.get('is_strike', False)) if is_strike is None else bool(is_strike)
            zone_name = (
                actual_zone_name
                or pitch.get('nominal_zone')
                or pitch.get('actual_zone')
                or 'heart'
            )
            return {
                'pitch': pitch,
                'zone_category': zone_category,
                'zone_name': str(zone_name),
                'is_strike': strike,
                'velocity': _number(pitch.get('velocity_mph'), 93.0),
                'pitch_category': str(pitch.get('pitch_category', 'Fastball')),
                'horizontal_break': abs(_number(pitch.get('horizontal_break_in'), 0.0)),
                'vertical_break': abs(
                    _number(pitch.get('induced_vertical_break_in'), 0.0)
                ),
                'pitcher_ratings': pitch.get('adjusted_ratings') or {},
            }

        # Legacy positional form: delivery is the zone category string.
        return {
            'pitch': {},
            'zone_category': str(delivery or 'SHADOW').upper(),
            'zone_name': str(actual_zone_name or 'heart'),
            'is_strike': bool(is_strike),
            'velocity': 93.0,
            'pitch_category': 'Fastball',
            'horizontal_break': 0.0,
            'vertical_break': 0.0,
            'pitcher_ratings': {},
        }

    def evaluate_swing(
        self,
        delivery: Any,
        actual_zone_name: Optional[str] = None,
        is_strike: Optional[bool] = None,
        balls: int = 0,
        strikes: int = 0,
        approach_mode: str = 'AUTO',
        *,
        pitch_sequence: Optional[Sequence[Dict[str, Any]]] = None,
        outs: int = 0,
        runners: Sequence[bool] = (False, False, False),
        score_diff: int = 0,
        inning: int = 1,
        pitcher_ratings: Optional[Dict[str, Any]] = None,
        team_strategy: Optional[Any] = None,
        flow_state: Optional[Any] = None,
        manager_override: Optional[Any] = None,
    ) -> SwingEvaluation:
        """Evaluates a pitch and returns the probability plus its factors."""
        info = self._normalize_pitch(delivery, actual_zone_name, is_strike)
        zone_class = self._zone_class(info['zone_category'], info['is_strike'])
        count_key = self._count_key(balls, strikes)
        strike = info['is_strike']
        sequence = list(pitch_sequence or [])

        config = MODEL_CONFIG
        base_logit = float(config['zone_logit'][zone_class])
        count_factor, two_strike_factor = _count_and_two_strike_factors(
            count_key, strikes, zone_class, base_logit, config
        )
        factors: Dict[str, float] = {
            'count': count_factor,
            'two_strike': two_strike_factor,
            'discipline': _discipline_factor(getattr(self.ratings, 'vision', config['discipline']['center']), strike, config),
            'hot_cold': _hot_cold_factor(self.ratings.zone_xwoba, info['zone_name'], strike, config),
            **_pitch_factors(info, strikes, pitcher_ratings, config),
            'sequence': _sequence_factor(
                sequence, info['pitch_category'], info['zone_name'], zone_class, strike, config
            ),
            'situation': _situation_factor(runners, outs, score_diff, inning, strike, config),
            'approach': _approach_factor(approach_mode, manager_override, zone_class, strike, config),
        }

        team_flow = _compute_team_flow_logit(
            team_strategy, flow_state, score_diff, zone_class=zone_class, config=config
        )
        if team_flow is not None:
            factors['team_flow'] = team_flow

        logit = base_logit + sum(factors.values())
        probability = _clamp(
            _sigmoid(logit),
            float(config['bounds']['min_probability']),
            float(config['bounds']['max_probability']),
        )
        will_swing = self.rng.random() < probability

        return SwingEvaluation(
            will_swing=will_swing,
            probability=probability,
            base_logit=base_logit,
            factors=factors,
            zone_class=zone_class,
            count_key=count_key,
            model_version=str(config['model_version']),
        )

    def decide_swing(
        self,
        delivery: Any,
        actual_zone_name: Optional[str] = None,
        is_strike: Optional[bool] = None,
        balls: int = 0,
        strikes: int = 0,
        approach_mode: str = 'AUTO',
        **kwargs: Any,
    ) -> Tuple[bool, float]:
        """
        Returns (will_swing, swing_probability).

        Accepts either a pitch-delivery dict from the PitchingEngine or the
        legacy positional form (zone_category, zone_name, is_strike, balls,
        strikes). Modern callers should pass the extended context as keywords.
        """
        evaluation = self.evaluate_swing(
            delivery,
            actual_zone_name=actual_zone_name,
            is_strike=is_strike,
            balls=balls,
            strikes=strikes,
            approach_mode=approach_mode,
            **kwargs,
        )
        return evaluation.will_swing, round(evaluation.probability, 3)
