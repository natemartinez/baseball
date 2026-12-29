"""
Batting Engine: Main Coordinator.

Coordinates in-game batter ratings, the swing/take decision, and contact
resolution into a single BatterActivity. The engine is a pure calculator:
it consumes a realized pitch delivery plus pre-pitch context and returns an
outcome. GameEngine remains the only mutable game-state machine.
"""

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Tuple, Union

from .bat import Bat, SwingInput, sanitize_delivery_for_bat
from .batter_info import BatterInstanceManager
from .contact import derive_fielding_rng, resolve_contact_outcome
from ..models.baserunner import Baserunner

from ..game_engine.physics.ball_flight import compute_batted_ball_trace

if TYPE_CHECKING:  # pragma: no cover - avoids a runtime import cycle
    from ..game_engine.orchestration.controllers import BatterReaction


@dataclass
class BatterActivity:
    """A completed batter-side result for one pitch."""
    decision: str
    swing_probability: float
    pitch_result: str
    call: str
    description: str
    is_in_play: bool
    is_strike: bool
    zone_name: str
    zone_category: str
    exit_velocity_mph: Optional[float]
    launch_angle_deg: Optional[float]
    spray_angle_deg: Optional[float]
    contact_quality: Optional[str]
    batter_ratings: Dict[str, Any]
    batted_ball: Optional[Dict[str, Any]] = None
    swing_decision: Optional[Dict[str, Any]] = None
    batter_runner: Optional[Baserunner] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'decision': self.decision,
            'swing_probability': self.swing_probability,
            'pitch_result': self.pitch_result,
            'call': self.call,
            'description': self.description,
            'is_in_play': self.is_in_play,
            'is_strike': self.is_strike,
            'zone_name': self.zone_name,
            'zone_category': self.zone_category,
            'exit_velocity_mph': self.exit_velocity_mph,
            'launch_angle_deg': self.launch_angle_deg,
            'spray_angle_deg': self.spray_angle_deg,
            'contact_quality': self.contact_quality,
            'batter_ratings': dict(self.batter_ratings),
            'batted_ball': dict(self.batted_ball) if self.batted_ball else None,
            'swing_decision': dict(self.swing_decision) if self.swing_decision else None,
        }


class BattingEngine:
    """
    Authoritative batting coordinator for an active pitch.

    Communicates between GameEngine and batting submodules (ratings, swing
    decision, contact physics). It never mutates count, bases, outs, or score.
    """

    def __init__(
        self,
        batter: Any,
        delivery: Dict[str, Any],
        rng: Optional[random.Random] = None,
        base_runners: Optional[Mapping[str, Any]] = None,
        batting_team: Optional[str] = None,
        inning: int = 1,
        score_diff: int = 0,
    ):
        if isinstance(batter, dict):
            try:
                from backend.engine.models.player import Player
                batter = Player.from_dict(batter)
            except ImportError:
                pass

        self.batter = batter
        self.delivery = delivery or {}
        self.rng = rng or random
        self._rng_source = self.rng
        self._fielding_rng = derive_fielding_rng(self.rng)
        self.base_runners = dict(base_runners or {})
        self.batting_team = batting_team
        self.inning = int(inning or 1)
        self.score_diff = int(score_diff or 0)

    def resolve(
        self,
        *,
        balls: int,
        strikes: int,
        outs: int,
        runners: Tuple[bool, bool, bool],
        situation: str,
        actual_zone_name: str,
        batter_approach: str = 'AUTO',
        pitcher_hand: str = 'R',
        reaction: Optional['BatterReaction'] = None,
        contact: Optional[Dict[str, Any]] = None,
        swing_input: Optional[Union[SwingInput, Dict[str, Any]]] = None,
        defense: Optional[Any] = None,
        base_runners: Optional[Mapping[str, Any]] = None,
        batting_team: Optional[str] = None,
        inning: Optional[int] = None,
        score_diff: Optional[int] = None,
    ) -> BatterActivity:
        """Resolves the batter's activity for the pitch in flight."""
        ratings = BatterInstanceManager.get_adjusted_ratings(
            self.batter,
            balls=balls,
            strikes=strikes,
            pitcher_hand=pitcher_hand,
        )
        zone_category = str(self.delivery.get('realized_zone_cat', 'SHADOW')).upper()
        is_strike = bool(self.delivery.get('is_strike', False))
        effective_base_runners = (
            base_runners if base_runners is not None else self.base_runners
        )
        effective_batting_team = batting_team if batting_team is not None else self.batting_team
        effective_inning = int(inning if inning is not None else self.inning)
        effective_score_diff = int(score_diff if score_diff is not None else self.score_diff)

        # Player-controlled contact: a precomputed contact report bypasses the AI
        # swing/contact RNG entirely and derives the outcome from landing point.
        if contact is not None:
            return self._resolve_contact_report(
                contact,
                ratings=ratings,
                actual_zone_name=actual_zone_name,
                zone_category=zone_category,
                is_strike=is_strike,
                defense=defense,
                runners=runners,
                outs=outs,
                base_runners=effective_base_runners,
                batting_team=effective_batting_team,
                inning=effective_inning,
                score_diff=effective_score_diff,
            )

        # Explicit swing_input (e.g., player-controlled bat aim/timing):
        # bypass AI swing/take decision and resolve directly via Bat.
        if swing_input is not None:
            parsed_swing = (
                SwingInput.from_dict(swing_input)
                if isinstance(swing_input, dict)
                else swing_input
            )
            if parsed_swing is None:
                return self._swinging_strike_activity(
                    ratings=ratings,
                    swing_probability=1.0,
                    actual_zone_name=actual_zone_name,
                    zone_category=zone_category,
                    is_strike=is_strike,
                    swing_decision=getattr(reaction, 'decision_factors', None),
                )
            return self._resolve_bat_swing(
                parsed_swing,
                ratings=ratings,
                actual_zone_name=actual_zone_name,
                zone_category=zone_category,
                is_strike=is_strike,
                pitcher_hand=pitcher_hand,
                swing_probability=1.0,
                swing_decision=getattr(reaction, 'decision_factors', None),
                defense=defense,
                runners=runners,
                outs=outs,
                base_runners=effective_base_runners,
                batting_team=effective_batting_team,
                inning=effective_inning,
                score_diff=effective_score_diff,
            )

        if reaction is None:
            # Direct callers keep the historical single-call behavior. The
            # adaptor is imported lazily to avoid a package import cycle.
            from backend.engine.ai.batting import AIBatterController

            reaction = AIBatterController(rng=self.rng).decide(
                delivery=self.delivery,
                ratings=ratings,
                actual_zone_name=actual_zone_name,
                balls=balls,
                strikes=strikes,
                approach=batter_approach,
                pitcher_ratings={'handedness': pitcher_hand},
            )

        decision = reaction.decision
        approach = reaction.approach or batter_approach
        swing_probability = reaction.swing_probability
        if swing_probability is None:
            swing_probability = 1.0 if decision == 'SWING' else 0.0

        if decision == 'TAKE':
            if is_strike:
                call = 'CALLED_STRIKE'
                description = f'Called strike ({actual_zone_name})'
            else:
                call = 'BALL'
                description = f'Ball ({zone_category.lower()})'

            return BatterActivity(
                decision='TAKE',
                swing_probability=swing_probability,
                pitch_result=call,
                call=call,
                description=description,
                is_in_play=False,
                is_strike=is_strike,
                zone_name=actual_zone_name,
                zone_category=zone_category,
                exit_velocity_mph=None,
                launch_angle_deg=None,
                spray_angle_deg=None,
                contact_quality=None,
                batter_ratings=ratings.to_dict(),
                swing_decision=getattr(reaction, 'decision_factors', None),
            )

        planned_swing = getattr(reaction, 'swing_input', None)
        if planned_swing is None:
            from backend.engine.ai.batting import CpuSwingPlanner

            bat = Bat.from_ratings(ratings)
            swing_rng = self._fielding_rng if self.rng is self._rng_source else derive_fielding_rng(self.rng)
            planned_swing = CpuSwingPlanner(ratings, bat, rng=swing_rng).plan_swing(
                self.delivery,
                actual_zone_name=actual_zone_name,
                balls=balls,
                strikes=strikes,
                approach_mode=approach,
                pitcher_hand=pitcher_hand,
            )

        return self._resolve_bat_swing(
            planned_swing,
            ratings=ratings,
            actual_zone_name=actual_zone_name,
            zone_category=zone_category,
            is_strike=is_strike,
            pitcher_hand=pitcher_hand,
            swing_probability=swing_probability,
            swing_decision=getattr(reaction, 'decision_factors', None),
            defense=defense,
            runners=runners,
            outs=outs,
            base_runners=effective_base_runners,
            batting_team=effective_batting_team,
            inning=effective_inning,
            score_diff=effective_score_diff,
        )

    def _swinging_strike_activity(
        self,
        *,
        ratings: Any,
        swing_probability: float,
        actual_zone_name: str,
        zone_category: str,
        is_strike: bool,
        swing_decision: Optional[Dict[str, Any]] = None,
    ) -> BatterActivity:
        pitch_name = str(self.delivery.get('selected_pitch', '4-Seam Fastball'))
        velocity = float(self.delivery.get('velocity_mph', 93.0) or 93.0)
        return BatterActivity(
            decision='SWING',
            swing_probability=swing_probability,
            pitch_result='SWINGING_STRIKE',
            call='SWINGING_STRIKE',
            description=f'Swinging strike on {pitch_name} ({velocity} mph)',
            is_in_play=False,
            is_strike=is_strike,
            zone_name=actual_zone_name,
            zone_category=zone_category,
            exit_velocity_mph=None,
            launch_angle_deg=None,
            spray_angle_deg=None,
            contact_quality=None,
            batter_ratings=ratings.to_dict(),
            batted_ball=None,
            swing_decision=swing_decision,
        )

    def _snapshot_batter_runner(
        self,
        ratings: Any,
        batting_team: Optional[str] = None,
    ) -> Baserunner:
        speed = float(getattr(ratings, 'speed', 75.0) or 75.0)
        team = batting_team if batting_team is not None else getattr(self.batter, 'team', None)
        return Baserunner.from_player(self.batter, team=team, speed=speed)

    def _resolve_bat_swing(
        self,
        swing_input: SwingInput,
        *,
        ratings: Any,
        actual_zone_name: str,
        zone_category: str,
        is_strike: bool,
        pitcher_hand: str,
        swing_probability: float,
        swing_decision: Optional[Dict[str, Any]] = None,
        defense: Optional[Any] = None,
        runners: Optional[Tuple[bool, bool, bool]] = None,
        outs: Optional[int] = None,
        base_runners: Optional[Mapping[str, Any]] = None,
        batting_team: Optional[str] = None,
        inning: int = 1,
        score_diff: int = 0,
    ) -> BatterActivity:
        bat = Bat.from_ratings(ratings)
        clean_delivery = sanitize_delivery_for_bat(self.delivery)
        bat_result = bat.resolve_swing(
            clean_delivery,
            swing_input,
            actual_zone_name=actual_zone_name,
            pitcher_hand=pitcher_hand,
        )
        if not bat_result.contacted:
            return self._swinging_strike_activity(
                ratings=ratings,
                swing_probability=swing_probability,
                actual_zone_name=actual_zone_name,
                zone_category=zone_category,
                is_strike=is_strike,
                swing_decision=swing_decision,
            )

        batter_runner = self._snapshot_batter_runner(ratings, batting_team)
        fielding_rng = self._fielding_rng if self.rng is self._rng_source else derive_fielding_rng(self.rng)
        outcome = resolve_contact_outcome(
            bat_result.exit_velocity_mph,
            bat_result.launch_angle_deg,
            bat_result.spray_angle_deg,
            batter_speed=batter_runner.speed,
            defense=defense,
            rng=fielding_rng,
            runners=runners,
            outs=outs,
            batter_runner=batter_runner,
            base_runners=base_runners,
            backspin_rpm=bat_result.backspin_rpm,
            sidespin_rpm=bat_result.sidespin_rpm,
        )
        if outcome is None:
            return self._swinging_strike_activity(
                ratings=ratings,
                swing_probability=swing_probability,
                actual_zone_name=actual_zone_name,
                zone_category=zone_category,
                is_strike=is_strike,
                swing_decision=swing_decision,
            )

        batted_ball = outcome.get('batted_ball')
        if batted_ball is None and (outcome.get('is_in_play') or outcome.get('call') == 'FOUL'):
            batted_ball = compute_batted_ball_trace(
                outcome.get('exit_velocity_mph'),
                outcome.get('launch_angle_deg'),
                outcome.get('spray_angle_deg'),
            )

        return BatterActivity(
            decision='SWING',
            swing_probability=swing_probability,
            pitch_result=outcome['call'],
            call=outcome['call'],
            description=outcome['description'],
            is_in_play=outcome['is_in_play'],
            is_strike=is_strike,
            zone_name=actual_zone_name,
            zone_category=zone_category,
            exit_velocity_mph=outcome.get('exit_velocity_mph'),
            launch_angle_deg=outcome.get('launch_angle_deg'),
            spray_angle_deg=outcome.get('spray_angle_deg'),
            contact_quality=outcome.get('contact_quality'),
            batter_ratings=ratings.to_dict(),
            batted_ball=batted_ball,
            swing_decision=swing_decision,
            batter_runner=batter_runner,
        )

    def _resolve_contact_report(
        self,
        contact: Dict[str, Any],
        *,
        ratings: Any,
        actual_zone_name: str,
        zone_category: str,
        is_strike: bool,
        defense: Optional[Any] = None,
        runners: Optional[Tuple[bool, bool, bool]] = None,
        outs: Optional[int] = None,
        base_runners: Optional[Mapping[str, Any]] = None,
        batting_team: Optional[str] = None,
        inning: int = 1,
        score_diff: int = 0,
    ) -> BatterActivity:
        """Builds a player-contact activity from a contact report."""
        base = {
            'decision': 'SWING',
            'swing_probability': 1.0,
            'is_strike': is_strike,
            'zone_name': actual_zone_name,
            'zone_category': zone_category,
            'batter_ratings': ratings.to_dict(),
        }

        if not bool(contact.get('contacted')):
            return BatterActivity(
                **base,
                pitch_result='SWINGING_STRIKE',
                call='SWINGING_STRIKE',
                description='Swing and a miss.',
                is_in_play=False,
                exit_velocity_mph=None,
                launch_angle_deg=None,
                spray_angle_deg=None,
                contact_quality=None,
                batted_ball=None,
            )

        batter_runner = self._snapshot_batter_runner(ratings, batting_team)
        fielding_rng = self._fielding_rng if self.rng is self._rng_source else derive_fielding_rng(self.rng)
        outcome = resolve_contact_outcome(
            contact.get('exit_velocity_mph'),
            contact.get('launch_angle_deg'),
            contact.get('spray_angle_deg'),
            batter_speed=batter_runner.speed,
            defense=defense,
            rng=fielding_rng,
            runners=runners,
            outs=outs,
            batter_runner=batter_runner,
            base_runners=base_runners,
            backspin_rpm=contact.get('backspin_rpm'),
            sidespin_rpm=contact.get('sidespin_rpm'),
        )
        if outcome is None:
            return BatterActivity(
                **base,
                pitch_result='SWINGING_STRIKE',
                call='SWINGING_STRIKE',
                description='Swing and a miss.',
                is_in_play=False,
                exit_velocity_mph=None,
                launch_angle_deg=None,
                spray_angle_deg=None,
                contact_quality=None,
                batted_ball=None,
            )

        return BatterActivity(
            **base,
            pitch_result=outcome['call'],
            call=outcome['call'],
            description=outcome['description'],
            is_in_play=outcome['is_in_play'],
            exit_velocity_mph=outcome['exit_velocity_mph'],
            launch_angle_deg=outcome['launch_angle_deg'],
            spray_angle_deg=outcome['spray_angle_deg'],
            contact_quality=outcome['contact_quality'],
            batted_ball=outcome['batted_ball'],
            batter_runner=batter_runner,
        )
