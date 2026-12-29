"""
MLB Statcast Authoritative Game Engine.

Implements the central simulation highway coordinating pitch execution,
batter reactions, count state, and telemetry serialization.
"""

import math
import random
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional

from backend.database.roster_store import roster_store
from backend.engine.models.baserunner import Baserunner, coerce_bases, coerce_runner
from backend.engine.models.lineup import select_starting_lineup
from backend.engine.models.player import Player
from backend.engine.models.team_strategy import NEUTRAL_TEAM_STRATEGY, TeamStrategyProfile
from .geometry import StrikeZone, determine_situation_category
from backend.engine.game_modes.mode_controller import ModeController
from .orchestration import (
    PitchFlowError,
    PitchFlowOrchestrator,
)
from .orchestration.packet_builder import (
    build_gameday_packet,
    build_pitch_details,
)
from .game_logic import (
    count_after_pitch,
    HalfInningState,
    switch_half_inning,
    BatterStatsTracker,
    GameSnapshot,
    StateDiff,
    apply_activity,
    swing_decision_telemetry_enabled,
    ManagerOverrides,
    TeamFlowTracker,
)
from .serialization import (
    build_arsenal_payload,
    build_state_payload,
    DEFAULT_ARSENAL_PAYLOAD,
)
from .game_logic.baserunning_decisions import (
    BaserunningControlMode,
    RunnerDecisionError,
    RunnerIntent,
    normalize_control_mode,
    plan_runner_decisions,
    validate_intent_for_decision,
)


SWING_DECISION_TELEMETRY = swing_decision_telemetry_enabled()
_DEFAULT_ARSENAL_PAYLOAD = DEFAULT_ARSENAL_PAYLOAD


@dataclass
class PendingRunnerDecision:
    pending: Any
    activity: Any
    decisions: List[Any]
    play_id: str
    batting_side: str


class GameEngine:
    @staticmethod
    def _ensure_player(player_or_dict: Any) -> Any:
        """Boundary guard: Ensures a participant is an authoritative Player object."""
        if player_or_dict is None:
            return None
        if isinstance(player_or_dict, dict) and Player is not None:
            return Player.from_dict(player_or_dict)
        return player_or_dict

    @staticmethod
    def _build_arsenal_payload(
        pitcher: Any, active_state: Optional[Any] = None
    ) -> List[Dict[str, Any]]:
        """Serializes the pitcher's hydrated arsenal for client display."""
        return build_arsenal_payload(pitcher, active_state=active_state)

    @staticmethod
    def _resolve_team_strategy(
        explicit_strategy: Optional[Any],
        team_name: str,
        roster: Optional[dict],
    ) -> TeamStrategyProfile:
        """Resolves a team's strategy profile from an explicit override or O(1) store lookup."""
        if explicit_strategy is not None:
            if isinstance(explicit_strategy, dict):
                return TeamStrategyProfile.from_dict(explicit_strategy)
            return explicit_strategy

        candidates: List[Any] = [team_name]
        if isinstance(roster, dict):
            candidates.extend([
                roster.get('team_id'),
                roster.get('team_name'),
                roster.get('name'),
                roster.get('abbreviation'),
            ])

        for candidate in candidates:
            if candidate is None or candidate == '':
                continue
            strategy = roster_store.get_team_strategy(candidate)
            if strategy is not NEUTRAL_TEAM_STRATEGY:
                return strategy
        return NEUTRAL_TEAM_STRATEGY

    @staticmethod
    def _coerce_manager_override(manager_override: Optional[Any]) -> Optional[ManagerOverrides]:
        """Normalizes an optional dict or ManagerOverrides payload."""
        if manager_override is None:
            return None
        if isinstance(manager_override, dict):
            return ManagerOverrides.from_dict(manager_override)
        return manager_override

    def __init__(
        self,
        home_roster: dict,
        away_roster: dict,
        home_name: Optional[str] = None,
        away_name: Optional[str] = None,
        seed: Optional[int] = None,
        batter_controller: Any = None,
        home_strategy: Optional[Any] = None,
        away_strategy: Optional[Any] = None,
    ):
        self.home_roster = home_roster
        self.away_roster = away_roster
        self.home_name = (
            home_name
            or (home_roster.get('team_name') if isinstance(home_roster, dict) else None)
            or 'Home'
        )
        self.away_name = (
            away_name
            or (away_roster.get('team_name') if isinstance(away_roster, dict) else None)
            or 'Away'
        )
        self.seed = seed
        self.rng = random.Random(seed)

        resolved_home_strategy = self._resolve_team_strategy(
            home_strategy, self.home_name, home_roster
        )
        resolved_away_strategy = self._resolve_team_strategy(
            away_strategy, self.away_name, away_roster
        )
        self._strategies_by_team: Dict[str, TeamStrategyProfile] = {
            self.home_name: resolved_home_strategy,
            self.away_name: resolved_away_strategy,
        }
        self._flow_by_team: Dict[str, TeamFlowTracker] = {
            self.home_name: TeamFlowTracker(),
            self.away_name: TeamFlowTracker(),
        }

        self.inning = 1
        self.top_bottom = 'TOP'  # 'TOP' (away bats), 'BOT' (home bats)
        self.outs = 0
        self.balls = 0
        self.strikes = 0
        self.score = {self.away_name: 0, self.home_name: 0}
        self.bases = {'first': None, 'second': None, 'third': None}
        self.game_over = False

        raw_away_lineup = away_roster.get('position_players', [])[:]
        raw_home_lineup = home_roster.get('position_players', [])[:]
        self.away_lineup = select_starting_lineup(
            [self._ensure_player(p) for p in raw_away_lineup if p]
        )
        self.home_lineup = select_starting_lineup(
            [self._ensure_player(p) for p in raw_home_lineup if p]
        )
        self.away_batter_idx = 0
        self.home_batter_idx = 0

        raw_away_pitchers = away_roster.get('pitchers', {}).get('starters', [None])
        raw_home_pitchers = home_roster.get('pitchers', {}).get('starters', [None])
        self.away_pitcher = self._ensure_player(raw_away_pitchers[0] if raw_away_pitchers else None)
        self.home_pitcher = self._ensure_player(raw_home_pitchers[0] if raw_home_pitchers else None)

        from ..pitching_engine import PitchingEngine

        self.away_pitcher_state = (
            PitchingEngine.create_pitcher_state(self.away_pitcher)
            if self.away_pitcher is not None
            else None
        )
        self.home_pitcher_state = (
            PitchingEngine.create_pitcher_state(self.home_pitcher)
            if self.home_pitcher is not None
            else None
        )
        if self.away_pitcher_state:
            self.away_pitcher_state.prebake_lineup_game_plan(
                home_roster.get('position_players', []),
                team_strategy=resolved_away_strategy,
            )
        if self.home_pitcher_state:
            self.home_pitcher_state.prebake_lineup_game_plan(
                away_roster.get('position_players', []),
                team_strategy=resolved_home_strategy,
            )

        self.pitch_count_home = 0
        self.pitch_count_away = 0
        self.session_pitch_count = 0
        self.state_revision = 0
        self._throw_seq = 0
        self._active_throw_id: Optional[str] = None
        self.recent_pitches_sequence: List[str] = []
        # Full pitch history for current plate appearance
        self.current_at_bat_pitches: List[Dict[str, Any]] = []

        self.strike_zone = StrikeZone()
        self.last_command_quality = 'TARGET_EXECUTED'
        # The orchestrator owns pitch phase and pending delivery snapshot
        self.orchestrator = PitchFlowOrchestrator(
            rng=self.rng, batter_controller=batter_controller
        )

        # Domain managers
        self._stats_tracker = BatterStatsTracker()
        self._pitcher_stats: Dict[str, Dict[str, int]] = {}
        self.mode_controller = ModeController(self)
        self.baserunning_control: Dict[str, str] = {
            'home': BaserunningControlMode.AUTO.value,
            'away': BaserunningControlMode.AUTO.value,
        }
        self._pending_runner_decision: Optional[PendingRunnerDecision] = None

    def get_pitcher_stats(self, pitcher: Any = None) -> Dict[str, int]:
        """Returns or initializes live pitching stats for a pitcher."""
        target = pitcher if pitcher is not None else self.current_pitcher_obj()
        base_pitcher = getattr(target, 'pitcher', target)
        key = BatterStatsTracker.stats_key(base_pitcher)
        return self._pitcher_stats.setdefault(
            key,
            {'strikeouts': 0, 'walks': 0, 'hits_allowed': 0, 'runs_allowed': 0},
        )

    # ─── Read-only Field Lookups ──────────────────────────────────────────────

    def current_batter_obj(self) -> Any:
        lineup = self.away_lineup if self.top_bottom == 'TOP' else self.home_lineup
        idx = self.away_batter_idx if self.top_bottom == 'TOP' else self.home_batter_idx
        if lineup and idx < len(lineup):
            return lineup[idx]
        return None

    def current_pitcher_obj(self) -> Any:
        pitcher = self.home_pitcher if self.top_bottom == 'TOP' else self.away_pitcher
        if pitcher is not None:
            return pitcher

        defensive_roster = self.home_roster if self.top_bottom == 'TOP' else self.away_roster
        defensive_team_name = self.home_name if self.top_bottom == 'TOP' else self.away_name
        starters = defensive_roster.get('pitchers', {}).get('starters', []) if defensive_roster else []
        bullpen = defensive_roster.get('pitchers', {}).get('bullpen', []) if defensive_roster else []
        for candidate in (starters + bullpen):
            if candidate:
                resolved = self._ensure_player(candidate)
                if self.top_bottom == 'TOP':
                    self.home_pitcher = resolved
                else:
                    self.away_pitcher = resolved
                return resolved

        default_pitcher = Player(
            name=f"{defensive_team_name} Pitcher",
            position="P",
            ratings={'control': 75, 'velocity': 94, 'break': 80, 'stamina': 75},
        )
        if self.top_bottom == 'TOP':
            self.home_pitcher = default_pitcher
        else:
            self.away_pitcher = default_pitcher
        return default_pitcher

    def _defending_team_name(self) -> str:
        return self.home_name if self.top_bottom == 'TOP' else self.away_name

    def _batting_team_name(self) -> str:
        return self.away_name if self.top_bottom == 'TOP' else self.home_name

    def _batting_side_key(self) -> str:
        return 'away' if self.top_bottom == 'TOP' else 'home'

    def get_baserunning_control(self) -> Dict[str, str]:
        control = getattr(self, 'baserunning_control', None)
        if not isinstance(control, dict):
            control = {}
        return {
            'home': str(control.get('home', 'AUTO')).upper(),
            'away': str(control.get('away', 'AUTO')).upper(),
        }

    def set_baserunning_control(self, team: Any, mode: Any) -> Dict[str, str]:
        if self.has_pending_pitch or getattr(self, '_pending_runner_decision', None) is not None:
            raise RuntimeError(
                'Cannot change baserunning control while a pitch or runner decision is pending'
            )
        team_key = str(team or '').strip().lower()
        if team_key not in ('home', 'away'):
            if team_key == str(self.home_name).strip().lower():
                team_key = 'home'
            elif team_key == str(self.away_name).strip().lower():
                team_key = 'away'
            else:
                raise ValueError("team must be 'home' or 'away'")
        normalized = normalize_control_mode(mode).value
        if not isinstance(getattr(self, 'baserunning_control', None), dict):
            self.baserunning_control = {'home': 'AUTO', 'away': 'AUTO'}
        self.baserunning_control[team_key] = normalized
        return self.get_baserunning_control()

    def _defending_team_strategy(self) -> TeamStrategyProfile:
        return self._strategies_by_team.get(self._defending_team_name(), NEUTRAL_TEAM_STRATEGY)

    def _batting_team_strategy(self) -> TeamStrategyProfile:
        return self._strategies_by_team.get(self._batting_team_name(), NEUTRAL_TEAM_STRATEGY)

    def _defending_flow_state(self) -> Any:
        tracker = self._flow_by_team.get(self._defending_team_name())
        if tracker is None:
            return None
        return tracker.snapshot(
            score_diff=-self._batting_score_diff(),
            inning=self.inning,
            outs=self.outs,
        )

    def _batting_flow_state(self) -> Any:
        tracker = self._flow_by_team.get(self._defending_team_name())
        if tracker is None:
            return None
        return tracker.snapshot(
            score_diff=self._batting_score_diff(),
            inning=self.inning,
            outs=self.outs,
        )

    def current_pitcher_state(self) -> Any:
        """Returns the ActivePitcherState for the pitcher currently on the mound."""
        self.current_pitcher_obj()
        from ..pitching_engine import PitchingEngine

        if self.top_bottom == 'TOP':
            if self.home_pitcher_state is None and self.home_pitcher is not None:
                self.home_pitcher_state = PitchingEngine.create_pitcher_state(self.home_pitcher)
                opp_lineup = getattr(self, 'away_lineup', None) or (
                    getattr(self, 'away_roster', {}).get('position_players', [])
                    if isinstance(getattr(self, 'away_roster', None), dict)
                    else []
                )
                self.home_pitcher_state.prebake_lineup_game_plan(
                    opp_lineup,
                    team_strategy=self._strategies_by_team.get(self.home_name),
                )
            return self.home_pitcher_state
        else:
            if self.away_pitcher_state is None and self.away_pitcher is not None:
                self.away_pitcher_state = PitchingEngine.create_pitcher_state(self.away_pitcher)
                opp_lineup = getattr(self, 'home_lineup', None) or (
                    getattr(self, 'home_roster', {}).get('position_players', [])
                    if isinstance(getattr(self, 'home_roster', None), dict)
                    else []
                )
                self.away_pitcher_state.prebake_lineup_game_plan(
                    opp_lineup,
                    team_strategy=self._strategies_by_team.get(self.away_name),
                )
            return self.away_pitcher_state

    def get_active_defense(self, manager_override: Optional[Any] = None) -> Any:
        """Returns the ActiveDefense spatial alignment for the currently defending team."""
        from .fielding_logic import ActiveDefense
        defending_lineup = self.home_lineup if self.top_bottom == 'TOP' else self.away_lineup
        pitcher = self.current_pitcher_obj()
        override = self._coerce_manager_override(manager_override)
        defense_override = (
            getattr(override, 'defense_alignment', None)
            if override is not None
            else None
        )
        return ActiveDefense.from_lineup(
            defending_lineup=defending_lineup,
            pitcher=pitcher,
            batter=self.current_batter_obj(),
            outs=self.outs,
            bases=self.bases,
            inning=self.inning,
            score_diff=-self._batting_score_diff(),
            team_strategy=self._defending_team_strategy(),
            flow_state=self._defending_flow_state(),
            defense_override=defense_override,
        )

    def build_pitcher_arsenal_payload(self) -> List[Dict[str, Any]]:
        """Builds client pitch arsenal payload using cached metrics from active pitcher state."""
        cur_p = self.current_pitcher_obj()
        cur_state = self.current_pitcher_state()
        return build_arsenal_payload(cur_p, active_state=cur_state)

    def get_game_state_payload(self) -> Dict[str, Any]:
        """Constructs the authoritative client payload representing current game state."""
        return build_state_payload(self)

    # ─── Batter Stats Delegators ──────────────────────────────────────────────

    @property
    def _batter_game_stats(self) -> Dict[str, Dict[str, int]]:
        return self._stats_tracker.all_stats()

    @_batter_game_stats.setter
    def _batter_game_stats(self, val: Dict[str, Dict[str, int]]) -> None:
        self._stats_tracker._stats = val

    def _copy_batter_stats(self) -> Dict[str, Dict[str, int]]:
        return self._stats_tracker.copy()

    def _batter_game_line(self, batter: Any) -> Dict[str, int]:
        return self._stats_tracker.get_line(batter)

    def _batter_stats_key(self, batter: Any) -> str:
        return self._stats_tracker.stats_key(batter)

    # ─── Game Mode FSM & State ────────────────────────────────────────────────

    def set_mode(self, mode: Any) -> Dict[str, Any]:
        """Switches game execution mode (e.g. 'NORMAL', 'PRACTICE')."""
        return self.mode_controller.set_mode(mode)

    @property
    def active_mode(self) -> str:
        """Current execution mode name."""
        return self.mode_controller.active_mode.value

    # ─── State Mutation & Order Advancement ───────────────────────────────────

    def _advance_batter_order(self) -> None:
        if self.top_bottom == 'TOP':
            self.away_batter_idx = (self.away_batter_idx + 1) % max(1, len(self.away_lineup))
        else:
            self.home_batter_idx = (self.home_batter_idx + 1) % max(1, len(self.home_lineup))
        self.current_at_bat_pitches = []

    def _batting_lineup(self) -> List[Any]:
        return self.away_lineup if self.top_bottom == 'TOP' else self.home_lineup

    def current_batter_idx(self) -> int:
        return self.away_batter_idx if self.top_bottom == 'TOP' else self.home_batter_idx

    def _batting_score_diff(self) -> int:
        """Signed run differential for the team currently batting."""
        if self.top_bottom == 'TOP':
            return self.score[self.away_name] - self.score[self.home_name]
        return self.score[self.home_name] - self.score[self.away_name]

    def _switch_half_inning(self) -> None:
        """Switches half-inning, resets count/bases/outs and clears sequence buffers."""
        state = HalfInningState(
            outs=self.outs,
            balls=self.balls,
            strikes=self.strikes,
            bases=self.bases,
            top_bottom=self.top_bottom,
            inning=self.inning,
            game_over=self.game_over,
        )
        new_state = switch_half_inning(state, self.score, self.home_name, self.away_name)
        self.outs = new_state.outs
        self.balls = new_state.balls
        self.strikes = new_state.strikes
        self.bases = new_state.bases
        self.top_bottom = new_state.top_bottom
        self.inning = new_state.inning
        self.game_over = new_state.game_over
        self.recent_pitches_sequence = []
        self.current_at_bat_pitches = []
        for tracker in getattr(self, '_flow_by_team', {}).values():
            tracker.reset_inning()

    def _commit(self, diff: StateDiff) -> None:
        """Single authoritative write point: applies a StateDiff to engine state."""
        self.balls = diff.balls
        self.strikes = diff.strikes
        self.outs = diff.outs
        self.bases = diff.bases
        for team, delta in (diff.score_delta or {}).items():
            self.score[team] = self.score.get(team, 0) + delta
        if diff.advance_batter:
            self._advance_batter_order()
        if diff.switch_half:
            self._switch_half_inning()
        if diff.game_over:
            self.game_over = True
        self.state_revision = int(getattr(self, 'state_revision', 0)) + 1

    def _batter_runner_snapshot(
        self,
        activity: Any,
        batter: Any,
        batting_team: Optional[str] = None,
    ) -> Baserunner:
        """Returns the immutable play snapshot for the batter-to-runner transition."""
        team = batting_team if batting_team is not None else self._batting_team_name()
        raw_runner = getattr(activity, 'batter_runner', None) if activity is not None else None
        if isinstance(raw_runner, Baserunner):
            if raw_runner.team != team:
                return replace(raw_runner, team=team)
            return raw_runner

        speed: Optional[float] = None
        ratings = getattr(activity, 'batter_ratings', None) if activity is not None else None
        if isinstance(ratings, Mapping):
            try:
                raw_speed = ratings.get('speed')
                if raw_speed is not None:
                    numeric = float(raw_speed)
                    if math.isfinite(numeric):
                        speed = numeric
            except (TypeError, ValueError):
                speed = None
        if speed is not None:
            return Baserunner.from_player(batter, team=team, speed=speed)
        return Baserunner.from_player(batter, team=team)

    def _compute_activity_diff(
        self,
        activity: Any,
        batter: Any,
        runner_decisions: Optional[Mapping[str, Any]] = None,
    ) -> StateDiff:
        """Computes a StateDiff from current engine state without committing it."""
        snapshot = GameSnapshot(
            balls=self.balls,
            strikes=self.strikes,
            outs=self.outs,
            bases=coerce_bases(self.bases),
            score=self.score,
            top_bottom=self.top_bottom,
            inning=self.inning,
            game_over=self.game_over,
        )
        batting_team = self._batting_team_name()
        batter_runner = self._batter_runner_snapshot(activity, batter, batting_team)
        context: Dict[str, Any] = {}
        try:
            context['defense'] = self.get_active_defense()
        except Exception:
            context['defense'] = None
        try:
            context['batting_aggression'] = float(
                getattr(self._batting_team_strategy(), 'baserunning_aggression', 1.0) or 1.0
            )
        except Exception:
            context['batting_aggression'] = 1.0
        context['inning'] = self.inning
        context['score_diff'] = self._batting_score_diff()
        context['rng'] = None if runner_decisions is not None else self.rng
        diff = apply_activity(
            snapshot,
            activity,
            batter_runner,
            batting_team,
            self._stats_tracker,
            baserunning_context=context,
            runner_decisions=runner_decisions,
        )
        if diff.pitch_result_override:
            activity.pitch_result = diff.pitch_result_override
            activity.call = diff.pitch_result_override
        if diff.description_override:
            activity.description = diff.description_override
        if diff.baserunning is not None:
            try:
                activity.baserunning = diff.baserunning
            except Exception:
                pass
        return diff

    def _apply_batter_activity(self, activity: Any, batter: Any) -> StateDiff:
        """Pure delegator: routes activity through pure mutator and commits diff."""
        diff = self._compute_activity_diff(activity, batter)
        batted_payload = getattr(activity, 'batted_ball', None)
        if isinstance(batted_payload, dict):
            batted_payload.pop('play_simulation', None)
        self._commit(diff)
        return diff

    # ─── Orchestrator Properties ──────────────────────────────────────────────

    @property
    def has_pending_pitch(self) -> bool:
        """True while a thrown ball is in flight awaiting batter activity."""
        return self.orchestrator.has_pending

    @property
    def has_pending_runner_decision(self) -> bool:
        """True while a manual runner-decision play is awaiting intents."""
        return getattr(self, '_pending_runner_decision', None) is not None

    @property
    def pending_runner_decisions(self) -> Optional[PendingRunnerDecision]:
        return getattr(self, '_pending_runner_decision', None)

    def _abandon_pending_runner_decision(self) -> None:
        if getattr(self, '_pending_runner_decision', None) is None:
            return
        self._pending_runner_decision = None
        if self.has_pending_pitch:
            self.orchestrator.reset()

    @property
    def last_pitch_context(self) -> Any:
        """Authoritative black-box PitchContext for the most recent pitch."""
        return getattr(self.orchestrator, 'context', None)

    @property
    def pitch_phase(self) -> str:
        """Current pitch-flow phase (owned by the orchestrator)."""
        return self.orchestrator.phase.value

    # ─── Pitch Highway API ────────────────────────────────────────────────────

    def throw_pitch(
        self,
        pitch_intent: Optional[str] = None,
        pitch_type: Optional[str] = None,
        target_zone: Optional[str] = None,
        custom_target: Optional[Dict[str, float]] = None,
        practice: bool = False,
        selection_mode: Optional[str] = None,
        pitch_name: Optional[str] = None,
        timing_tier: Optional[str] = None,
        timing_label: Optional[str] = None,
        pitch_effectiveness: Optional[float] = None,
        delivery: Optional[Dict[str, Any]] = None,
        manager_override: Optional[Any] = None,
        batter_approach: str = 'AUTO',
    ) -> Dict[str, Any]:
        """
        Stage 1 — Throw the ball.
        Runs pitching pipeline through delivery execution and returns flight telemetry.
        """
        if self.mode_controller.is_practice_active and delivery is None and not practice:
            return {
                'status': 'error',
                'message': 'Batting practice is active; use the practice endpoints.',
            }
        if self.game_over:
            return {'status': 'error', 'message': 'Game is over'}
        if self.has_pending_runner_decision:
            return {
                'status': 'error',
                'message': 'Runner decisions are pending; resolve them before throwing another pitch.',
            }
        if self.has_pending_pitch:
            return {
                'status': 'error',
                'message': 'A pitch is already in flight; resolve it before throwing another.',
            }

        pitcher = self.current_pitcher_state() or self.current_pitcher_obj()
        batter = self.current_batter_obj()

        if timing_tier is None and getattr(getattr(self, 'home_roster', None), 'get', lambda k: None)('name') == 'Calibration':
            timing_tier = 'GOOD'
            timing_label = 'GOOD'

        if self.top_bottom == 'TOP':
            self.pitch_count_home += 1
            cur_pitch_count = self.pitch_count_home
        else:
            self.pitch_count_away += 1
            cur_pitch_count = self.pitch_count_away
        self.session_pitch_count += 1

        base_runners = coerce_bases(self.bases)
        r1 = base_runners['first'] is not None
        r2 = base_runners['second'] is not None
        r3 = base_runners['third'] is not None
        sit_category = determine_situation_category(
            self.balls, self.strikes, self.outs, r1, r2, r3
        )

        from ..pitching_engine.pitch_selection import PitchSelectionError

        override = self._coerce_manager_override(manager_override)

        try:
            started = self.orchestrator.start_pitch(
                pitcher=pitcher,
                batter=batter,
                balls=self.balls,
                strikes=self.strikes,
                outs=self.outs,
                runners=(r1, r2, r3),
                situation=sit_category,
                pitch_count=cur_pitch_count,
                recent_pitches=self.recent_pitches_sequence,
                pitch_intent=pitch_intent,
                pitch_type=pitch_type,
                target_zone=target_zone,
                custom_target=custom_target,
                selection_mode=selection_mode,
                pitch_name=pitch_name,
                pitch_sequence=[dict(pitch) for pitch in self.current_at_bat_pitches],
                score_diff=self._batting_score_diff(),
                inning=self.inning,
                timing_tier=timing_tier,
                timing_label=timing_label,
                pitch_effectiveness=pitch_effectiveness,
                delivery=delivery,
                defending_strategy=self._defending_team_strategy(),
                batting_strategy=self._batting_team_strategy(),
                defending_flow=self._defending_flow_state(),
                batting_flow=self._batting_flow_state(),
                manager_override=override,
                batter_approach=batter_approach,
                await_human_input=bool(practice or self.mode_controller.is_practice_active),
                base_runners=base_runners,
                batting_team=self._batting_team_name(),
            )
        except (PitchFlowError, PitchSelectionError) as error:
            return {'status': 'error', 'message': str(error)}

        delivery = started['delivery']
        actual_zone_name = started['actual_zone_name']
        self.recent_pitches_sequence.append(delivery['selected_pitch'])

        pending_result = {
            'call': None,
            'isStrike': delivery['is_strike'],
            'exitVelocityMph': None,
            'launchAngleDeg': None,
            'description': 'Pitch in flight - awaiting batter activity',
        }

        ctx = self.orchestrator.context
        gameday_packet = started.get('gameday_packet') or (
            build_gameday_packet(ctx, pending_result, rng=self.rng)
            if ctx
            else {}
        )
        pitch_details = started.get('pitch_details') or (
            build_pitch_details(
                ctx,
                description='Pitch in flight',
                gameday_packet=gameday_packet,
            )
            if ctx
            else {}
        )

        self.state_revision = int(getattr(self, 'state_revision', 0)) + 1
        game_state = self.get_game_state_payload()
        self._throw_seq = int(getattr(self, '_throw_seq', 0)) + 1
        throw_id = f"t{self._throw_seq}-r{self.state_revision}"
        self._active_throw_id = throw_id
        return {
            'status': 'success',
            'phase': 'THROWN',
            'throw_id': throw_id,
            'state_revision': self.state_revision,
            'execution': {
                'ability_tier': delivery.get('ability_tier'),
                'timing_tier': delivery.get('timing_tier'),
                'timing_label': delivery.get('timing_label'),
                'base_radius_inches': delivery.get('base_radius_inches'),
                'executed_radius_inches': delivery.get('executed_radius_inches'),
                'radial_miss_inches': delivery.get('radial_miss_inches', delivery.get('radial_miss_in', 0.0)),
                'realized_x': delivery.get('realized_x'),
                'realized_z': delivery.get('realized_z'),
            },
            'pitch_details': pitch_details,
            'gameday_packet': gameday_packet,
            'game_state': game_state,
            'pitch': pitch_details,
            'game': game_state,
            'bat_spec': started.get('bat_spec'),
            'cpu_swing_plan': started.get('cpu_swing_plan'),
        }

    def resolve_pitch(
        self,
        batter_approach: Optional[str] = None,
        batter_decision: Optional[str] = None,
        contact: Optional[Dict[str, Any]] = None,
        swing_input: Optional[Dict[str, Any]] = None,
        practice: bool = False,
        manager_override: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Stage 2 — Batter activity.
        Delegates reaction and contact to orchestrator, then commits state.
        """
        if self.mode_controller.is_practice_active and not practice:
            return {
                'status': 'error',
                'message': 'Batting practice is active; use the practice endpoints.',
            }
        if self.has_pending_runner_decision:
            return {
                'status': 'error',
                'message': 'Runner decisions are pending; resolve them before another pitch action.',
            }
        if not self.has_pending_pitch:
            return {'status': 'error', 'message': 'No pitch in flight to resolve'}

        override = self._coerce_manager_override(manager_override)
        pending_override = getattr(
            getattr(self.orchestrator, 'pending', None), 'manager_override', None
        )
        effective_override = ManagerOverrides.merge(pending_override, override)

        try:
            defense = self.get_active_defense(manager_override=effective_override)
            outcome = self.orchestrator.resolve_pitch(
                batter_decision=batter_decision,
                batter_approach=batter_approach,
                contact=contact,
                swing_input=swing_input,
                defense=defense,
                manager_override=effective_override,
            )
        except PitchFlowError as error:
            return {'status': 'error', 'message': str(error)}

        if outcome['phase'] == 'AWAITING_REACTION':
            game_state = self.get_game_state_payload()
            return {
                'status': 'success',
                'phase': 'AWAITING_REACTION',
                'state_revision': self.state_revision,
                'play_id': f"p-{self.state_revision}-{getattr(self, '_active_throw_id', '')}",
                'reaction_context': outcome.get('reaction_context'),
                'game_state': game_state,
                'game': game_state,
            }

        return self._finalize_resolved_pitch(
            outcome['pending'], outcome['activity']
        )

    def submit_batter_reaction(
        self, decision: str, batter_approach: str = 'AUTO'
    ) -> Dict[str, Any]:
        """Future-facing facade for user-controlled batter reaction."""
        if self.has_pending_runner_decision:
            return {
                'status': 'error',
                'message': 'Runner decisions are pending; resolve them before another pitch action.',
            }
        try:
            outcome = self.orchestrator.submit_reaction(
                decision, approach=batter_approach
            )
        except PitchFlowError as error:
            return {'status': 'error', 'message': str(error)}
        return self._finalize_resolved_pitch(
            outcome['pending'], outcome['activity']
        )

    def resolve_runner_decisions(
        self,
        runner_decisions: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Commits a pending manual baserunner decision play exactly once."""
        plan = getattr(self, '_pending_runner_decision', None)
        if plan is None:
            return {
                'status': 'error',
                'message': 'No pending runner decision to resolve',
                'code': 'NO_PENDING_RUNNER_DECISION',
            }
        if runner_decisions is None:
            runner_decisions = {}
        if not isinstance(runner_decisions, Mapping):
            return {
                'status': 'error',
                'message': 'runner_decisions must be an object mapping decision_id to intent',
                'code': 'INVALID_RUNNER_DECISION',
            }

        decision_map = {d.decision_id: d for d in plan.decisions}
        provided: Dict[str, Any] = {}
        for raw_key, raw_value in runner_decisions.items():
            key = str(raw_key)
            if key not in decision_map:
                return {
                    'status': 'error',
                    'message': f'Unknown runner decision id: {key}',
                    'code': 'INVALID_RUNNER_DECISION',
                }
            provided[key] = raw_value

        resolved: Dict[str, str] = {}
        for decision in plan.decisions:
            raw_intent = provided.get(decision.decision_id, RunnerIntent.AUTO)
            try:
                intent = validate_intent_for_decision(decision, raw_intent)
            except RunnerDecisionError as error:
                return {
                    'status': 'error',
                    'message': str(error),
                    'code': 'INVALID_RUNNER_DECISION',
                }
            if intent is RunnerIntent.AUTO:
                resolved[decision.decision_id] = str(decision.auto_intent)
            else:
                resolved[decision.decision_id] = intent.value

        stats_before = self._copy_batter_stats()
        try:
            outcome = self._finalize_resolved_pitch(
                plan.pending,
                plan.activity,
                runner_decisions=resolved,
                allow_defer=False,
            )
        except RunnerDecisionError as error:
            self._stats_tracker._stats = stats_before
            return {
                'status': 'error',
                'message': str(error),
                'code': 'INVALID_RUNNER_DECISION',
            }
        except Exception:
            self._stats_tracker._stats = stats_before
            raise
        return outcome

    def _finalize_resolved_pitch(
        self,
        pending: Any,
        activity: Any,
        runner_decisions: Optional[Mapping[str, Any]] = None,
        allow_defer: bool = True,
    ) -> Dict[str, Any]:
        """Applies resolved activity to state and constructs response payload."""
        if (
            runner_decisions is None
            and allow_defer
            and getattr(self, '_pending_runner_decision', None) is None
        ):
            side = self._batting_side_key()
            mode = str(self.get_baserunning_control().get(side, 'AUTO')).upper()
            if mode == BaserunningControlMode.MANUAL.value:
                defense = None
                try:
                    defense = self.get_active_defense()
                except Exception:
                    defense = None
                try:
                    aggression = float(
                        getattr(self._batting_team_strategy(), 'baserunning_aggression', 1.0) or 1.0
                    )
                except Exception:
                    aggression = 1.0
                snapshot_runner = self._batter_runner_snapshot(activity, pending.batter)
                batted = getattr(activity, 'batted_ball', None)
                decisions = plan_runner_decisions(
                    self.bases,
                    snapshot_runner,
                    int(self.outs),
                    str(getattr(activity, 'pitch_result', '') or '').upper(),
                    batted_ball=batted if isinstance(batted, dict) else None,
                    defense=defense,
                    batting_aggression=aggression,
                    rng=self.rng,
                    inning=self.inning,
                    score_diff=self._batting_score_diff(),
                )
                if decisions:
                    play_id = f"p-{self.state_revision}-{getattr(self, '_active_throw_id', '')}"
                    self._pending_runner_decision = PendingRunnerDecision(
                        pending=pending,
                        activity=activity,
                        decisions=decisions,
                        play_id=play_id,
                        batting_side=side,
                    )
                    self.orchestrator.await_runner_decisions()
                    ctx = self.orchestrator.context
                    pitch_details = getattr(ctx, 'pitch_details', None) if ctx else None
                    gameday_packet = getattr(ctx, 'gameday_packet', None) if ctx else None
                    game_state = self.get_game_state_payload()
                    response_pitch_details = (
                        dict(pitch_details) if isinstance(pitch_details, dict) else pitch_details
                    )
                    response_gameday = (
                        dict(gameday_packet) if isinstance(gameday_packet, dict) else gameday_packet
                    )
                    return {
                        'status': 'success',
                        'phase': 'AWAITING_RUNNER_DECISIONS',
                        'play_id': play_id,
                        'state_revision': self.state_revision,
                        'runner_decisions': [d.to_dict() for d in decisions],
                        'pitch_details': response_pitch_details,
                        'gameday_packet': response_gameday,
                        'game_state': game_state,
                        'pitch': response_pitch_details,
                        'game': game_state,
                    }

        balls_after, strikes_after = count_after_pitch(
            pending.balls, pending.strikes, activity.pitch_result
        )
        delivery_dict = pending.delivery if isinstance(pending.delivery, dict) else {}
        target_zone_val = (
            delivery_dict.get('target_zone')
            or delivery_dict.get('nominal_zone')
            or delivery_dict.get('intended_zone')
            or pending.actual_zone_name
        )

        diff = self._compute_activity_diff(
            activity, pending.batter, runner_decisions=runner_decisions
        )
        batted_payload = getattr(activity, 'batted_ball', None)
        if isinstance(batted_payload, dict):
            batted_payload.pop('play_simulation', None)
        self.current_at_bat_pitches.append({
            'pitch_name': delivery_dict.get('selected_pitch', '4-Seam Fastball'),
            'pitch_category': delivery_dict.get('pitch_category', 'Fastball'),
            'zone_name': pending.actual_zone_name,
            'target_zone': target_zone_val,
            'zone_category': pending.zone_category,
            'is_strike': pending.is_strike,
            'result': activity.pitch_result,
            'balls': balls_after,
            'strikes': strikes_after,
        })
        if diff.pitch_result_override or diff.description_override or diff.baserunning:
            active_ctx = self.orchestrator.context
            if active_ctx is not None:
                packet = getattr(active_ctx, 'gameday_packet', None)
                if isinstance(packet, dict):
                    res_section = packet.setdefault('result', {})
                    if diff.pitch_result_override:
                        res_section['call'] = diff.pitch_result_override
                    if diff.description_override:
                        res_section['description'] = diff.description_override
                    if diff.baserunning is not None:
                        res_section['baserunning'] = diff.baserunning
                details_obj = getattr(active_ctx, 'pitch_details', None)
                if isinstance(details_obj, dict):
                    if diff.pitch_result_override:
                        details_obj['pitch_result'] = diff.pitch_result_override
                    if diff.description_override:
                        details_obj['description'] = diff.description_override
                    if diff.baserunning is not None:
                        details_obj['baserunning'] = diff.baserunning
        pitcher_line = self.get_pitcher_stats(pending.pitcher)
        result_upper = str(getattr(activity, 'pitch_result', '') or '').upper()
        if diff.advance_batter and result_upper == 'BALL':
            pitcher_line['walks'] += 1
        elif diff.advance_batter and result_upper in ('CALLED_STRIKE', 'SWINGING_STRIKE'):
            pitcher_line['strikeouts'] += 1
        elif result_upper in ('SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN'):
            pitcher_line['hits_allowed'] += 1
        runs_scored_on_play = sum((diff.score_delta or {}).values())
        if runs_scored_on_play > 0:
            pitcher_line['runs_allowed'] += int(runs_scored_on_play)

        defending_tracker = self._flow_by_team.get(self._defending_team_name())
        if defending_tracker is not None:
            defending_tracker.record_pitch(
                pitch_result=activity.pitch_result,
                exit_velocity_mph=getattr(activity, 'exit_velocity_mph', None),
                pa_ended=bool(diff.advance_batter),
                pitch_category=delivery_dict.get('pitch_category'),
            )
            runs_scored = sum((diff.score_delta or {}).values())
            if runs_scored > 0:
                defending_tracker.record_runs_allowed(runs_scored)

        self._commit(diff)
        self.orchestrator.mark_applied()

        strike_check = activity.is_strike
        pitch_result_type = activity.pitch_result
        call = activity.call
        description = activity.description
        exit_velo = activity.exit_velocity_mph
        launch_angle = activity.launch_angle_deg

        result_payload = {
            'call': call,
            'isStrike': strike_check,
            'exitVelocityMph': exit_velo,
            'launchAngleDeg': launch_angle,
            'description': description,
        }
        if diff.baserunning is not None:
            result_payload['baserunning'] = diff.baserunning

        ctx = self.orchestrator.context
        gameday_packet = getattr(ctx, 'gameday_packet', None) or (
            build_gameday_packet(ctx, result_payload, rng=self.rng) if ctx else {}
        )
        pitch_details = getattr(ctx, 'pitch_details', None) or (
            build_pitch_details(
                ctx,
                description=description,
                result_type=pitch_result_type,
                batter_decision='SWING' if activity.decision == 'SWING' else 'TAKE',
                exit_velo=exit_velo,
                launch_angle=launch_angle,
                spray_angle=activity.spray_angle_deg,
                batted_ball=activity.batted_ball,
                swing_decision=getattr(activity, 'swing_decision', None),
                gameday_packet=gameday_packet,
            )
            if ctx
            else {}
        )

        if diff.baserunning is not None and isinstance(pitch_details, dict):
            pitch_details['baserunning'] = diff.baserunning
        batted_trace = getattr(activity, 'batted_ball', None)
        batted_trace = batted_trace if isinstance(batted_trace, dict) else {}
        outcome_locked = bool(batted_trace.get('outcome_locked', False))
        resolution_mode = str(
            batted_trace.get('resolution_mode')
            or ('locked' if outcome_locked else 'contested')
        )
        if isinstance(pitch_details, dict):
            pitch_details['outcome_locked'] = outcome_locked
            pitch_details['resolution_mode'] = resolution_mode
        self.orchestrator.finish()
        if getattr(self, '_pending_runner_decision', None) is not None:
            self._pending_runner_decision = None
        game_state = self.get_game_state_payload()
        play_id = f"p-{self.state_revision}-{getattr(self, '_active_throw_id', '')}"
        self._active_throw_id = None
        return {
            'status': 'success',
            'phase': 'RESOLVED',
            'play_id': play_id,
            'state_revision': self.state_revision,
            'outcome_locked': outcome_locked,
            'resolution_mode': resolution_mode,
            'pitch_details': pitch_details,
            'gameday_packet': gameday_packet,
            'game_state': game_state,
            'pitch': pitch_details,
            'game': game_state,
        }

    def pitch(
        self,
        pitch_intent: Optional[str] = None,
        pitch_type: Optional[str] = None,
        target_zone: Optional[str] = None,
        custom_target: Optional[Dict[str, float]] = None,
        batter_approach: str = 'AUTO',
        selection_mode: Optional[str] = None,
        pitch_name: Optional[str] = None,
        timing_tier: Optional[str] = None,
        timing_label: Optional[str] = None,
        pitch_effectiveness: Optional[float] = None,
        manager_override: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Synchronous throw + resolve convenience wrapper."""
        override = self._coerce_manager_override(manager_override)
        thrown = self.throw_pitch(
            pitch_intent=pitch_intent,
            pitch_type=pitch_type,
            target_zone=target_zone,
            custom_target=custom_target,
            batter_approach=batter_approach,
            selection_mode=selection_mode,
            pitch_name=pitch_name,
            timing_tier=timing_tier,
            timing_label=timing_label,
            pitch_effectiveness=pitch_effectiveness,
            manager_override=override,
        )
        if thrown.get('status') != 'success':
            return thrown
        resolved = self.resolve_pitch(
            batter_approach=batter_approach,
            manager_override=override,
        )
        if 'execution' in thrown and 'execution' not in resolved:
            resolved['execution'] = thrown['execution']
        return resolved

    def pitching_engine(
        self,
        pitch_intent: Optional[str] = None,
        pitch_type: Optional[str] = None,
        target_zone: Optional[str] = None,
        custom_target: Optional[Dict[str, float]] = None,
        batter_approach: str = 'AUTO',
        selection_mode: Optional[str] = None,
        pitch_name: Optional[str] = None,
        timing_tier: Optional[str] = None,
        timing_label: Optional[str] = None,
        pitch_effectiveness: Optional[float] = None,
        manager_override: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Public alias for pitch()."""
        return self.pitch(
            pitch_intent=pitch_intent,
            pitch_type=pitch_type,
            target_zone=target_zone,
            custom_target=custom_target,
            batter_approach=batter_approach,
            selection_mode=selection_mode,
            pitch_name=pitch_name,
            timing_tier=timing_tier,
            timing_label=timing_label,
            pitch_effectiveness=pitch_effectiveness,
            manager_override=manager_override,
        )

    def sim_at_bat(self) -> Dict[str, Any]:
        """Simulates pitches until the current at-bat concludes."""
        if self.has_pending_pitch:
            return {
                'status': 'error',
                'message': 'A pitch is in flight; resolve it before simulating an at-bat.',
            }
        loops = 0
        last_result = None
        while loops < 15:
            loops += 1
            last_result = self.pitch()
            if self.balls == 0 and self.strikes == 0:
                break
        return last_result or self.pitch()

    def calculate_strategy_and_intent(
        self,
        state: Optional[Dict[str, Any]] = None,
        manager_override: Optional[Any] = None,
    ) -> Dict[str, Any]:
        from ..pitching_engine.pitch_selection import calculate_strategy_and_intent

        batter = (
            state.get('current_batter', {})
            if state
            else (self.current_batter_obj() or {})
        )
        pitcher = (
            state.get('current_pitcher', {})
            if state
            else (self.current_pitcher_obj() or {})
        )
        return calculate_strategy_and_intent(
            outs=self.outs,
            balls=self.balls,
            strikes=self.strikes,
            bases=self.bases,
            batter=batter,
            pitcher=pitcher,
            active_state=self.current_pitcher_state(),
            pitch_sequence=[dict(p) for p in self.current_at_bat_pitches],
            team_strategy=self._defending_team_strategy(),
            flow_state=self._defending_flow_state(),
            manager_override=self._coerce_manager_override(manager_override),
        )
