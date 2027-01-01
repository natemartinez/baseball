"""
Pitch selection modes, resolved selection model, and the selection resolver.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional

from ...batting_engine.batter_info.batters import _resolve_strike_zone_bounds
from ...game_engine.geometry.gameday_math import resolve_zone_bounds
from ..pitcher_info.pitch_objects import Pitch, PitchArsenal
from .intent import (
    PitchSelectionError,
    TargetIntent,
    normalize_pitch_intent,
    pitch_specific_zone,
    resolve_target_intent,
)
from .strategy import PitchStrategy


class PitchSelectionMode(str, Enum):
    """Who selected the pitch."""

    AI = 'AI'
    USER = 'USER'


@dataclass(frozen=True)
class PitchSelection:
    """The fully resolved pitch choice plus its tactical target."""

    mode: PitchSelectionMode
    source: str
    pitch_name: str
    pitch: Optional[Pitch]
    velocity_mph: float
    spin_rpm: int
    strategy_name: str
    rationale: str
    repertoire_probabilities: Dict[str, float]
    dynamic_modifier: float
    recommended_zone: str
    target_intent: TargetIntent
    pitch_intent: Optional[str] = None
    team_adjustments: Optional[Dict[str, Any]] = None


def _value_from_player(player: Any, *keys: str) -> Any:
    if player is None:
        return None
    if isinstance(player, dict):
        for key in keys:
            value = player.get(key)
            if value:
                return value
        vitals = player.get('vitals') or {}
        if isinstance(vitals, dict):
            for key in keys:
                value = vitals.get(key)
                if value:
                    return value
        return None
    for key in keys:
        value = getattr(player, key, None)
        if value:
            return value
    vitals = getattr(player, 'vitals', None)
    if isinstance(vitals, dict):
        for key in keys:
            value = vitals.get(key)
            if value:
                return value
    return None


def _pitcher_hand(strategy: PitchStrategy) -> str:
    raw = _value_from_player(getattr(strategy, 'pitcher', None), 'throws', 'handedness')
    return 'L' if str(raw or 'R').upper().startswith('L') else 'R'


def _batter_side(strategy: PitchStrategy, pitcher_hand: str) -> str:
    batter = getattr(strategy, 'batter', None)
    raw = _value_from_player(batter, 'bats')
    if raw is None:
        raw = _value_from_player(batter, 'handedness')
    if raw is None:
        matchup_plan = getattr(strategy, 'matchup_plan', None)
        plan_side = getattr(matchup_plan, 'batter_side', None)
        if plan_side:
            return 'L' if str(plan_side).upper().startswith('L') else 'R'
    text = str(raw or 'R').upper()
    if text.startswith('S'):
        return 'L' if pitcher_hand == 'R' else 'R'
    return 'L' if text.startswith('L') else 'R'


def _normalize_mode(mode: Any) -> Optional[PitchSelectionMode]:
    if mode is None or mode == '':
        return None
    if isinstance(mode, PitchSelectionMode):
        return mode
    normalized = str(mode).strip().upper()
    valid = {selection.value for selection in PitchSelectionMode}
    if normalized not in valid:
        raise PitchSelectionError(
            "selection_mode must be 'ai' or 'user'"
        )
    return PitchSelectionMode(normalized)


def select_pitch(
    strategy: PitchStrategy,
    arsenal: PitchArsenal,
    balls: int,
    strikes: int,
    situation: str = 'NEUTRAL',
    recent_pitches: Optional[List[str]] = None,
    selection_mode: Optional[str] = None,
    pitch_name: Optional[str] = None,
    pitch_intent: Optional[str] = None,
    target_zone: Optional[str] = None,
    custom_target: Optional[Dict[str, float]] = None,
    double_play_situation: bool = False,
    rng=None,
    pitch_sequence: Optional[List[Dict[str, Any]]] = None,
    team_strategy: Optional[Any] = None,
    flow_state: Optional[Any] = None,
    manager_override: Optional[Any] = None,
    sz_bot: Optional[float] = None,
    sz_top: Optional[float] = None,
    batter_side: Optional[str] = None,
) -> PitchSelection:
    """
    Resolves who selects the pitch, the concrete pitch, and the target intent.

    AI selection performs the same weighted draw at the same point in the RNG
    sequence as the historical implementation. User selection
    resolves the requested pitch without drawing a random pitch.
    """
    mode = _normalize_mode(selection_mode)
    if mode is None:
        mode = PitchSelectionMode.USER if pitch_name else PitchSelectionMode.AI

    if mode is PitchSelectionMode.AI and pitch_name:
        raise PitchSelectionError(
            "selection_mode 'ai' does not accept a pitch_name"
        )
    if mode is not PitchSelectionMode.AI and not pitch_name:
        raise PitchSelectionError(
            "selection_mode 'user' requires a pitch_name"
        )

    effective_pitch_intent = pitch_intent
    if effective_pitch_intent is None and manager_override is not None:
        override_intent = getattr(manager_override, 'pitch_intent', None)
        if override_intent:
            effective_pitch_intent = override_intent

    normalized_intent = normalize_pitch_intent(effective_pitch_intent)

    # Resolve recent pitches and prior pitch target details from pitch_sequence if available
    effective_recent = recent_pitches
    last_pitch_name = None
    last_target_zone = None

    if pitch_sequence and len(pitch_sequence) >= 1:
        effective_recent = [
            str(p.get('pitch_name') or p.get('selected_pitch'))
            for p in pitch_sequence
            if isinstance(p, dict) and (p.get('pitch_name') or p.get('selected_pitch'))
        ]
        last_entry = pitch_sequence[-1]
        if isinstance(last_entry, dict):
            last_pitch_name = last_entry.get('pitch_name') or last_entry.get('selected_pitch')
            last_target_zone = last_entry.get('target_zone') or last_entry.get('nominal_zone') or last_entry.get('zone_name')
    elif effective_recent and len(effective_recent) >= 1:
        last_pitch_name = effective_recent[-1]

    if mode is PitchSelectionMode.AI:
        strat_result = strategy.choose_pitch(
            balls=balls,
            strikes=strikes,
            situation=situation,
            recent_pitches=effective_recent,
            double_play_situation=double_play_situation,
            team_strategy=team_strategy,
            flow_state=flow_state,
            manager_override=manager_override,
        )
        selected_pitch_name = strat_result['selected_pitch']
        selected_pitch = arsenal.get(selected_pitch_name)
        velocity_mph = float(strat_result['velocity_mph'])
        spin_rpm = int(strat_result['spin_rpm'])
    else:
        selected_pitch = arsenal.get(pitch_name)
        if selected_pitch is None:
            raise PitchSelectionError(f'Unknown pitch: {pitch_name}')
        strat_result = strategy.build_plan(
            balls=balls,
            strikes=strikes,
            situation=situation,
            recent_pitches=effective_recent,
            double_play_situation=double_play_situation,
            team_strategy=team_strategy,
            flow_state=flow_state,
            manager_override=manager_override,
        )
        selected_pitch_name = selected_pitch.name
        velocity_mph = float(selected_pitch.velocity_mph)
        spin_rpm = int(selected_pitch.spin_rpm)

    pitcher_hand = _pitcher_hand(strategy)
    effective_batter_side = (
        batter_side
        if batter_side is not None
        else _batter_side(strategy, pitcher_hand)
    )
    if sz_bot is None and sz_top is None:
        eff_sz_bot, eff_sz_top = resolve_zone_bounds(
            *_resolve_strike_zone_bounds(getattr(strategy, 'batter', None))
        )
    else:
        eff_sz_bot, eff_sz_top = resolve_zone_bounds(sz_bot, sz_top)

    if normalized_intent is None and target_zone is None and not custom_target:
        strat_result = dict(strat_result)
        strat_result['recommended_zone'] = pitch_specific_zone(
            strat_result['recommended_zone'],
            selected_pitch_name,
            pitcher_hand=pitcher_hand,
            batter_side=effective_batter_side,
            last_pitch_name=last_pitch_name,
            last_target_zone=last_target_zone,
        )

    target = resolve_target_intent(
        recommended_zone=strat_result['recommended_zone'],
        balls=balls,
        strikes=strikes,
        pitch_intent=normalized_intent,
        target_zone=target_zone,
        custom_target=custom_target,
        rng=rng,
        sz_bot=eff_sz_bot,
        sz_top=eff_sz_top,
        batter_side=effective_batter_side,
    )

    return PitchSelection(
        mode=mode,
        source=mode.value,
        pitch_name=selected_pitch_name,
        pitch=selected_pitch,
        velocity_mph=velocity_mph,
        spin_rpm=spin_rpm,
        strategy_name=strat_result['strategy_name'],
        rationale=strat_result['rationale'],
        repertoire_probabilities=dict(strat_result['repertoire_probabilities']),
        dynamic_modifier=float(strat_result['dynamic_modifier']),
        recommended_zone=strat_result['recommended_zone'],
        target_intent=target,
        pitch_intent=normalized_intent,
        team_adjustments=strat_result.get('team_adjustments'),
    )
