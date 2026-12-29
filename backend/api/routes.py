"""
Authoritative REST API Routes for Baseball Simulation.
Provides strict contract parity with React Native Expo client and Android clients.
"""

from contextlib import contextmanager
import os
import math

from flask import Blueprint, current_app, g, jsonify, request
from typing import Any, Dict, Iterator, List, Optional, Tuple

from backend.api.play_cache import make_state_patch
from backend.api.sessions import DEFAULT_SESSION_ID, SessionManager, SessionState, validate_session_id
from backend.database.roster_store import roster_store
from backend.engine.game_engine import GameEngine, PitchFlowError
from backend.engine.game_engine.state_version import RULES_VERSION
from backend.engine.game_engine.game_logic import ManagerOverrides

api_bp = Blueprint('api', __name__)

# Backward-compatible alias for route callers & tests
get_all_teams = roster_store.get_all_teams


def _get_session_manager() -> SessionManager:
    manager = current_app.extensions.get('session_manager')
    if manager is None:
        manager = SessionManager()
        current_app.extensions['session_manager'] = manager
    return manager


@api_bp.before_request
def _validate_request_session():
    try:
        g.session_id = validate_session_id(request.headers.get('X-Session-Id'))
    except ValueError as err:
        return jsonify({'status': 'error', 'message': str(err)}), 400


@contextmanager
def _with_session() -> Iterator[SessionState]:
    session_id = getattr(g, 'session_id', DEFAULT_SESSION_ID)
    with _get_session_manager().checkout(session_id) as session:
        yield session


def load_team_roster(team_identifier: Any, season: int = 2026) -> dict:
    """Retrieves hydrated Player objects via in-memory RosterStore in O(1) time."""
    roster = roster_store.get_roster(team_identifier, season=season, clone=True)
    if roster:
        return roster
    fallback = roster_store.get_roster(1, season=season, clone=True)
    return fallback if fallback else {
        'team_id': 1,
        'team_name': str(team_identifier),
        'all_players': [],
        'position_players': [],
        'pitchers': {'starters': [], 'bullpen': []},
    }

def get_or_create_engine(session: SessionState) -> GameEngine:
    if session.engine is None:
        teams = roster_store.get_all_teams()
        home_team = teams[0] if len(teams) > 0 else {'id': 1, 'name': 'New York Mets'}
        away_team = teams[1] if len(teams) > 1 else {'id': 2, 'name': 'New York Yankees'}

        session.home_roster = load_team_roster(home_team['id'])
        session.away_roster = load_team_roster(away_team['id'])

        session.engine = GameEngine(
            session.home_roster,
            session.away_roster,
            session.home_roster['team_name'],
            session.away_roster['team_name'],
        )
    return session.engine


@api_bp.route('/')
def index():
    """API-only root; the client UI is served separately by Expo."""
    return jsonify({
        'status': 'ok',
        'service': 'baseball-simulation-api',
        'message': 'REST API only. Start the Expo client for the UI.',
        'health': '/api/health',
    })


@api_bp.route('/api/health')
def health():
    session_id = getattr(g, 'session_id', DEFAULT_SESSION_ID)
    session = _get_session_manager().peek(session_id)
    return jsonify({
        'status': 'ok',
        'engine': 'python-statcast-v4.8',
        'port': int(os.environ.get('PORT', '5050')),
        'active_game': bool(session is not None and session.engine is not None),
    })


@api_bp.route('/api/state', methods=['GET'])
def state():
    with _with_session() as session:
        return jsonify(_build_state_payload(session=session))


def _serialize_roster_lineup(
    team_id: Any,
    team_name: str,
    roster: Optional[dict],
    lineup_players_source: Optional[list] = None,
) -> dict:
    lineup_players = []
    source_players = (
        lineup_players_source
        if lineup_players_source is not None
        else (roster.get('position_players', []) if isinstance(roster, dict) else [])
    )
    for order_idx, p in enumerate(source_players[:9]):
        if not p:
            continue
        order_num = order_idx + 1
        power_val = int(p.get_rating('Power', 80)) if hasattr(p, 'get_rating') else 80
        contact_val = int(p.get_rating('Contact', 80)) if hasattr(p, 'get_rating') else 80
        lineup_players.append({
            'batting_order': order_num,
            'player': {
                'id': getattr(p, 'id', order_idx + 1) or (order_idx + 1),
                'name': getattr(p, 'name', str(p)),
                'jersey_number': int(p.number) if hasattr(p, 'number') and str(p.number).isdigit() else 99,
                'position': getattr(p, 'position', 'DH'),
                'team': team_name,
            },
            'ratings': f"Power {power_val} / Contact {contact_val}"
        })

    return {
        'team_id': team_id,
        'team_name': team_name,
        'lineup': lineup_players,
    }


def _serialize_roster_rotation(team_id: Any, team_name: str, roster: Optional[dict]) -> dict:
    starters_list = []
    bullpen_list = []
    if isinstance(roster, dict):
        pitchers = roster.get('pitchers', {}) if isinstance(roster.get('pitchers'), dict) else {}
        for s_idx, sp in enumerate(pitchers.get('starters', [])):
            if not sp:
                continue
            starters_list.append({
                'id': getattr(sp, 'id', 100 + s_idx) or (100 + s_idx),
                'name': getattr(sp, 'name', str(sp)),
                'jersey_number': int(sp.number) if hasattr(sp, 'number') and str(sp.number).isdigit() else 26,
                'position': getattr(sp, 'position', 'SP'),
                'team': team_name,
            })

        for b_idx, rp in enumerate(pitchers.get('bullpen', [])):
            if not rp:
                continue
            bullpen_list.append({
                'id': getattr(rp, 'id', 200 + b_idx) or (200 + b_idx),
                'name': getattr(rp, 'name', str(rp)),
                'jersey_number': int(rp.number) if hasattr(rp, 'number') and str(rp.number).isdigit() else 99,
                'position': getattr(rp, 'position', 'RP'),
                'team': team_name,
            })

    return {
        'team_id': team_id,
        'team_name': team_name,
        'starters': starters_list,
        'bullpen': bullpen_list,
    }


def _build_state_payload(engine=None, session: Optional[SessionState] = None):
    if engine is None:
        if session is not None:
            engine = get_or_create_engine(session)
        else:
            with _with_session() as active_session:
                return _build_state_payload(session=active_session)

    game_payload = engine.get_game_state_payload()

    home_roster = getattr(engine, 'home_roster', None) or (session.home_roster if session else None) or {}
    away_roster = getattr(engine, 'away_roster', None) or (session.away_roster if session else None) or {}

    home_name = (
        getattr(engine, 'home_name', None)
        or (home_roster.get('team_name') if isinstance(home_roster, dict) else None)
        or 'Home'
    )
    away_name = (
        getattr(engine, 'away_name', None)
        or (away_roster.get('team_name') if isinstance(away_roster, dict) else None)
        or 'Away'
    )

    home_id = (
        home_roster.get('team_id')
        if isinstance(home_roster, dict) and home_roster.get('team_id') is not None
        else 1
    )
    away_id = (
        away_roster.get('team_id')
        if isinstance(away_roster, dict) and away_roster.get('team_id') is not None
        else 2
    )

    active_teams = [
        (home_id, home_name, home_roster),
        (away_id, away_name, away_roster),
    ]

    home_engine_lineup = getattr(engine, 'home_lineup', None)
    away_engine_lineup = getattr(engine, 'away_lineup', None)
    lineups_data = [
        _serialize_roster_lineup(home_id, home_name, home_roster, home_engine_lineup),
        _serialize_roster_lineup(away_id, away_name, away_roster, away_engine_lineup),
    ]
    rotations_data = [
        _serialize_roster_rotation(team_id, team_name, roster)
        for team_id, team_name, roster in active_teams
    ]

    return {
        'teams': [home_name, away_name],
        'game': game_payload,
        'game_state': game_payload,
        'state_revision': game_payload.get('state_revision', 0),
        'rules_version': RULES_VERSION,
        'lineups': lineups_data,
        'rotations': rotations_data,
    }


def _parse_seed(data: dict):
    seed = data.get('seed')
    if seed is None:
        return None
    try:
        return int(seed)
    except (TypeError, ValueError) as error:
        raise ValueError('seed must be an integer') from error


VALID_PITCH_INTENTS = ('STRIKE', 'CHASE', 'WASTE')
VALID_SELECTION_MODES = ('ai', 'user')


def _normalize_pitch_intent(value):
    """Normalizes the tactical target goal or rejects it with a 400."""
    if value is None or value == '':
        return None
    if not isinstance(value, str):
        raise ValueError('pitch_intent must be one of STRIKE, CHASE, or WASTE')
    normalized = value.strip().upper()
    if not normalized:
        return None
    if normalized not in VALID_PITCH_INTENTS:
        raise ValueError('pitch_intent must be one of STRIKE, CHASE, or WASTE')
    return normalized


def _parse_pitch_request(data: dict) -> dict:
    pitch_intent = _normalize_pitch_intent(data.get('pitch_intent'))
    pitch_name = data.get('pitch_name') or data.get('pitch_type')
    target_zone = data.get('target_zone')
    raw_approach = data.get('batter_approach', 'AUTO')
    if raw_approach is None:
        batter_approach = 'AUTO'
    elif not isinstance(raw_approach, str):
        raise ValueError('batter_approach must be a string')
    else:
        batter_approach = raw_approach.strip() or 'AUTO'

    selection_mode = data.get('selection_mode')
    if selection_mode is None or selection_mode == '':
        # Legacy callers omit the mode. A pitch field implies a user choice.
        selection_mode = 'user' if pitch_name else 'ai'
    else:
        if not isinstance(selection_mode, str):
            raise ValueError("selection_mode must be 'ai' or 'user'")
        selection_mode = selection_mode.strip().lower()
        if selection_mode not in VALID_SELECTION_MODES:
            raise ValueError("selection_mode must be 'ai' or 'user'")
        if selection_mode == 'ai' and pitch_name:
            raise ValueError("selection_mode 'ai' does not accept a pitch name")
        if selection_mode == 'user' and not pitch_name:
            raise ValueError("selection_mode 'user' requires a pitch_name")

    if pitch_name is not None and not isinstance(pitch_name, str):
        raise ValueError('pitch_name must be a string')

    raw_timing_tier = data.get('timing_tier')
    timing_tier = None
    if raw_timing_tier is not None:
        if not isinstance(raw_timing_tier, str):
            raise ValueError("timing_tier must be a string")
        norm_tier = raw_timing_tier.strip().upper()
        if not norm_tier:
            timing_tier = None
        elif norm_tier not in ('PERFECT', 'GOOD', 'OKAY', 'POOR'):
            raise ValueError(f"Invalid timing_tier: '{raw_timing_tier}'. Must be one of PERFECT, GOOD, OKAY, POOR")
        else:
            timing_tier = norm_tier

    raw_timing_label = data.get('timing_label')
    timing_label = None
    if raw_timing_label is not None:
        if not isinstance(raw_timing_label, str):
            raise ValueError("timing_label must be a string")
        norm_label = raw_timing_label.strip()
        timing_label = norm_label if norm_label else None

    custom_target = None
    if 'target_x' in data or 'target_z' in data:
        if 'target_x' not in data or 'target_z' not in data:
            raise ValueError('Both target_x and target_z must be provided together')
        try:
            tx = float(data['target_x'])
            tz = float(data['target_z'])
        except (TypeError, ValueError) as error:
            raise ValueError('target_x and target_z must be numbers') from error
        if not math.isfinite(tx) or not math.isfinite(tz):
            raise ValueError('target_x and target_z must be finite numbers')
        if abs(tx) > 50.0 or abs(tz) > 50.0:
            raise ValueError('target_x and target_z are out of realistic bounds')
        custom_target = {'x': tx, 'z': tz}

    pitch_effectiveness = None
    if 'pitch_effectiveness' in data and data['pitch_effectiveness'] is not None:
        try:
            pitch_effectiveness = float(data['pitch_effectiveness'])
        except (TypeError, ValueError):
            pitch_effectiveness = None

    manager_override = _parse_manager_override(data)

    return {
        'selection_mode': selection_mode,
        'pitch_name': pitch_name,
        'pitch_intent': pitch_intent,
        'target_zone': target_zone,
        'custom_target': custom_target,
        'batter_approach': batter_approach,
        'timing_tier': timing_tier,
        'timing_label': timing_label,
        'pitch_effectiveness': pitch_effectiveness,
        'manager_override': manager_override,
    }


def _pitch_response(outcome: dict, status_code: int = 200):
    response = jsonify(outcome)
    response.status_code = status_code
    revision = outcome.get('state_revision')
    if revision is None and isinstance(outcome.get('game_state'), dict):
        revision = outcome['game_state'].get('state_revision')
    if revision is not None:
        response.headers['X-State-Revision'] = str(revision)
    response.headers['X-Rules-Version'] = RULES_VERSION
    return response


def _parse_action_id(data: dict) -> Optional[str]:
    raw = data.get('action_id')
    if raw is None or raw == '':
        return None
    if not isinstance(raw, str):
        raise ValueError('action_id must be a string')
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > 128:
        raise ValueError('action_id must be 1-128 characters')
    return cleaned


def _parse_client_revision(data: dict) -> Optional[int]:
    raw = data.get('client_state_revision')
    if raw is None or raw == '':
        return None
    if isinstance(raw, bool):
        raise ValueError('client_state_revision must be an integer')
    try:
        return int(raw)
    except (TypeError, ValueError) as error:
        raise ValueError('client_state_revision must be an integer') from error


def _finalize_play_route_response(
    session: SessionState,
    action_id: Optional[str],
    data: dict,
    before_state: Optional[dict],
    outcome: dict,
) -> dict:
    """Applies revision metadata, optional state patch, and idempotency cache."""
    response_outcome = dict(outcome)
    if outcome.get('status') != 'success':
        return response_outcome

    after_state = outcome.get('game_state')
    revision = outcome.get('state_revision')
    if revision is None and isinstance(after_state, dict):
        revision = after_state.get('state_revision')
    if revision is not None:
        response_outcome['state_revision'] = revision

    if outcome.get('phase') == 'AWAITING_RUNNER_DECISIONS':
        if action_id:
            session.play_cache.put(action_id, response_outcome)
        return response_outcome

    prefer_patch = bool(data.get('prefer_patch'))
    if prefer_patch and isinstance(before_state, dict) and isinstance(after_state, dict):
        before_revision = before_state.get('state_revision')
        client_revision = _parse_client_revision(data)
        if client_revision is not None and before_revision == client_revision:
            response_outcome['state_patch'] = make_state_patch(before_state, after_state)
            response_outcome['base_state_revision'] = before_revision
            response_outcome['patch_applied'] = True
            response_outcome.pop('game_state', None)
            response_outcome.pop('game', None)
        else:
            response_outcome['patch_applied'] = False

    if action_id:
        session.play_cache.put(action_id, response_outcome)
    return response_outcome


def _pitch_error_status(outcome: dict) -> int:
    message = str(outcome.get('message', '')).lower()
    if 'in flight' in message:
        return 409
    return 400


def _parse_practice_pitch_request(data: dict) -> dict:
    pitch_name = data.get('pitch_name') or data.get('pitch_type')
    if not pitch_name:
        raise ValueError('pitch_name is required for practice pitches')
    if 'target_x' not in data or 'target_z' not in data:
        raise ValueError('target_x and target_z are required for practice pitches')
    try:
        target_x = float(data['target_x'])
        target_z = float(data['target_z'])
    except (TypeError, ValueError) as error:
        raise ValueError('target_x and target_z must be numbers') from error
    if not math.isfinite(target_x) or not math.isfinite(target_z):
        raise ValueError('target_x and target_z must be finite')

    return {
        'pitch_name': str(pitch_name),
        'target_zone': data.get('target_zone'),
        'custom_target': {'x': target_x, 'z': target_z},
    }


def _parse_manager_override(data: dict) -> Optional[ManagerOverrides]:
    raw = data.get('manager_override')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('manager_override must be an object')
    return ManagerOverrides.from_dict(raw)


def _parse_batter_decision(data: dict):
    decision = data.get('batter_decision')
    if decision is None:
        return None
    normalized = str(decision).upper()
    if normalized not in ('SWING', 'TAKE'):
        raise ValueError("batter_decision must be 'SWING' or 'TAKE'")
    return normalized


def _parse_batter_approach(data: dict):
    approach = data.get('batter_approach')
    if approach is None:
        return None
    if not isinstance(approach, str):
        raise ValueError('batter_approach must be a string')
    return approach


def _parse_contact(data: dict):
    """
    Parses a legacy client contact report.

    Invalid or non-finite contact data degrades to a swing miss so a malformed
    client payload never loses or corrupts a pending pitch.
    """
    raw = data.get('contact')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return {'contacted': False}
    if not bool(raw.get('contacted')):
        return {'contacted': False}

    def finite(key):
        try:
            value = float(raw.get(key))
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value):
            return None
        return value

    exit_velocity = finite('exit_velocity_mph')
    launch_angle = finite('launch_angle_deg')
    spray_angle = finite('spray_angle_deg')
    if exit_velocity is None or launch_angle is None or spray_angle is None:
        return {'contacted': False}

    report = {
        'contacted': True,
        'exit_velocity_mph': max(45.0, min(122.0, exit_velocity)),
        'launch_angle_deg': max(-25.0, min(78.0, launch_angle)),
        'spray_angle_deg': max(-65.0, min(65.0, spray_angle)),
    }

    for key in ('contact_offset_ft', 'bat_speed_mph', 'charge', 'timing_offset_ms'):
        value = finite(key)
        if value is not None:
            report[key] = value
    return report


def _parse_swing_input(data: dict) -> Optional[Dict[str, Any]]:
    """
    Parses a player swing_input payload.

    Returns None when omitted or null, or {'invalid': True} for malformed or
    non-finite payloads so BattingEngine degrades cleanly to SWINGING_STRIKE.
    """
    raw = data.get('swing_input')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return {'invalid': True}

    def finite(key: str, default: Optional[float] = None) -> Optional[float]:
        if key not in raw or raw[key] is None:
            return default
        value = raw[key]
        if isinstance(value, bool):
            return None
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(numeric):
            return None
        return numeric

    aim_x = finite('aim_x')
    aim_y = finite('aim_y')
    timing_offset_ms = finite('timing_offset_ms', 0.0)
    charge = finite('charge', 0.5)
    if aim_x is None or aim_y is None or timing_offset_ms is None or charge is None:
        return {'invalid': True}

    return {
        'aim_x': max(-3.5, min(3.5, aim_x)),
        'aim_y': max(1.0, min(5.0, aim_y)),
        'timing_offset_ms': max(-150.0, min(150.0, timing_offset_ms)),
        'charge': max(0.0, min(1.0, charge)),
    }


@api_bp.route('/api/start_game', methods=['POST'])
def start_game():
    data = request.get_json(silent=True) or {}
    try:
        seed = _parse_seed(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    teams = roster_store.get_all_teams()
    # Default to 1 (Home: Mets) and 2 (Away: Yankees) if not specified
    home_id = data.get('home_team_id') or data.get('home_team') or (teams[0]['id'] if teams else 1)
    away_id = data.get('away_team_id') or data.get('away_team') or (teams[1]['id'] if len(teams) > 1 else 2)

    with _with_session() as session:
        session.home_roster = load_team_roster(home_id)
        session.away_roster = load_team_roster(away_id)

        session.engine = GameEngine(
            session.home_roster,
            session.away_roster,
            home_name=session.home_roster['team_name'],
            away_name=session.away_roster['team_name'],
            seed=seed,
        )
        session.play_cache.clear()
        payload = session.engine.get_game_state_payload()
        return jsonify(payload)


@api_bp.route('/api/pitch', methods=['POST'])
def pitch():
    """
    [DEPRECATED] Legacy atomic pitch execution.
    Executes pitch and resolves outcome in a single step, bypassing 3D animation.
    Clients should use POST /api/pitch/throw (Stage 1) followed by
    POST /api/pitch/resolve (Stage 2) instead.
    """
    data = request.get_json(silent=True) or {}
    try:
        options = _parse_pitch_request(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        outcome = engine.pitch(
            selection_mode=options['selection_mode'],
            pitch_name=options['pitch_name'],
            pitch_intent=options['pitch_intent'],
            target_zone=options['target_zone'],
            custom_target=options['custom_target'],
            batter_approach=options['batter_approach'],
            timing_tier=options.get('timing_tier'),
            timing_label=options.get('timing_label'),
            manager_override=options.get('manager_override'),
        )
        return _pitch_response(
            outcome,
            200 if outcome.get('status') == 'success' else _pitch_error_status(outcome),
        )


@api_bp.route('/api/pitch/throw', methods=['POST'])
def throw_pitch():
    data = request.get_json(silent=True) or {}
    try:
        options = _parse_pitch_request(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        outcome = engine.throw_pitch(
            selection_mode=options['selection_mode'],
            pitch_name=options['pitch_name'],
            pitch_intent=options['pitch_intent'],
            target_zone=options['target_zone'],
            custom_target=options['custom_target'],
            timing_tier=options['timing_tier'],
            timing_label=options['timing_label'],
            pitch_effectiveness=options.get('pitch_effectiveness'),
            manager_override=options.get('manager_override'),
            batter_approach=options['batter_approach'],
        )
        return _pitch_response(outcome, 200 if outcome.get('status') == 'success' else _pitch_error_status(outcome))


@api_bp.route('/api/pitch/resolve', methods=['POST'])
def resolve_pitch():
    data = request.get_json(silent=True) or {}
    try:
        batter_decision = _parse_batter_decision(data)
        batter_approach = _parse_batter_approach(data)
        manager_override = _parse_manager_override(data)
        action_id = _parse_action_id(data)
        _parse_client_revision(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        if action_id:
            cached = session.play_cache.get(action_id)
            if cached is not None:
                response = _pitch_response(cached, 200 if cached.get('status') == 'success' else _pitch_error_status(cached))
                response.headers['X-Idempotent-Replay'] = 'true'
                return response
        before_state = None
        if bool(data.get('prefer_patch')) and engine.has_pending_pitch:
            before_state = engine.get_game_state_payload()
        outcome = engine.resolve_pitch(
            batter_approach=batter_approach,
            batter_decision=batter_decision,
            contact=_parse_contact(data),
            swing_input=_parse_swing_input(data),
            manager_override=manager_override,
        )
        outcome = _finalize_play_route_response(session, action_id, data, before_state, outcome)
        return _pitch_response(outcome, 200 if outcome.get('status') == 'success' else _pitch_error_status(outcome))


@api_bp.route('/api/pitch/resolve_runners', methods=['POST'])
def resolve_runner_decisions():
    data = request.get_json(silent=True) or {}
    try:
        action_id = _parse_action_id(data)
        _parse_client_revision(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    raw_decisions = data.get('runner_decisions', data.get('runner_actions'))
    if raw_decisions is None:
        raw_decisions = {}
    if not isinstance(raw_decisions, dict):
        return jsonify({
            'status': 'error',
            'message': 'runner_decisions must be an object mapping decision_id to intent',
            'code': 'INVALID_RUNNER_DECISION',
        }), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        if action_id:
            cached = session.play_cache.get(action_id)
            if cached is not None:
                response = _pitch_response(
                    cached,
                    200 if cached.get('status') == 'success' else _pitch_error_status(cached),
                )
                response.headers['X-Idempotent-Replay'] = 'true'
                return response
        if not engine.has_pending_runner_decision:
            return _pitch_response(
                {
                    'status': 'error',
                    'message': 'No pending runner decision to resolve',
                    'code': 'NO_PENDING_RUNNER_DECISION',
                },
                409,
            )
        before_state = None
        if bool(data.get('prefer_patch')):
            before_state = engine.get_game_state_payload()
        outcome = engine.resolve_runner_decisions(raw_decisions)
        if outcome.get('status') != 'success':
            status_code = 409 if outcome.get('code') == 'NO_PENDING_RUNNER_DECISION' else 400
            return _pitch_response(outcome, status_code)
        outcome = _finalize_play_route_response(session, action_id, data, before_state, outcome)
        return _pitch_response(
            outcome,
            200 if outcome.get('status') == 'success' else _pitch_error_status(outcome),
        )


@api_bp.route('/api/baserunning/control', methods=['POST'])
def set_baserunning_control():
    data = request.get_json(silent=True) or {}
    team = data.get('team', data.get('side'))
    mode = data.get('mode')
    if mode is None:
        return jsonify({'status': 'error', 'message': 'mode is required'}), 400
    with _with_session() as session:
        engine = get_or_create_engine(session)
        try:
            control = engine.set_baserunning_control(team, mode)
        except RuntimeError as error:
            return jsonify({'status': 'error', 'message': str(error)}), 409
        except ValueError as error:
            return jsonify({'status': 'error', 'message': str(error)}), 400
        payload = _build_state_payload(engine=engine, session=session)
        payload['status'] = 'success'
        payload['baserunning_control'] = control
        return jsonify(payload)


@api_bp.route('/api/mode', methods=['POST'])
def set_game_mode():
    data = request.get_json(silent=True) or {}
    mode = data.get('mode', 'NORMAL')
    with _with_session() as session:
        engine = get_or_create_engine(session)
        try:
            engine.set_mode(mode)
        except Exception as error:
            return jsonify({'status': 'error', 'message': str(error)}), 400
        return jsonify(_build_state_payload(engine=engine, session=session))


@api_bp.route('/api/practice/start', methods=['POST'])
def start_practice():
    with _with_session() as session:
        engine = get_or_create_engine(session)
        try:
            engine.set_mode('PRACTICE')
        except PitchFlowError as error:
            return jsonify({'status': 'error', 'message': str(error)}), 409
        session.play_cache.clear()
        return jsonify(_build_state_payload(engine=engine, session=session))


@api_bp.route('/api/practice/pitch/throw', methods=['POST'])
def practice_throw_pitch():
    data = request.get_json(silent=True) or {}
    try:
        options = _parse_practice_pitch_request(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        outcome = engine.mode_controller.throw_pitch(
            pitch_name=options['pitch_name'],
            target_zone=options['target_zone'],
            custom_target=options['custom_target'],
        )
        return _pitch_response(
            outcome,
            200 if outcome.get('status') == 'success' else _pitch_error_status(outcome),
        )


@api_bp.route('/api/practice/pitch/resolve', methods=['POST'])
def practice_resolve_pitch():
    data = request.get_json(silent=True) or {}
    try:
        batter_decision = _parse_batter_decision(data)
        batter_approach = _parse_batter_approach(data)
        action_id = _parse_action_id(data)
        _parse_client_revision(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    with _with_session() as session:
        engine = get_or_create_engine(session)
        if action_id:
            cached = session.play_cache.get(action_id)
            if cached is not None:
                response = _pitch_response(cached, 200 if cached.get('status') == 'success' else _pitch_error_status(cached))
                response.headers['X-Idempotent-Replay'] = 'true'
                return response
        before_state = engine.get_game_state_payload() if bool(data.get('prefer_patch')) else None
        outcome = engine.mode_controller.resolve_pitch(
            batter_approach=batter_approach,
            batter_decision=batter_decision,
            contact=_parse_contact(data),
            swing_input=_parse_swing_input(data),
        )
        outcome = _finalize_play_route_response(session, action_id, data, before_state, outcome)
        return _pitch_response(
            outcome,
            200 if outcome.get('status') == 'success' else _pitch_error_status(outcome),
        )


@api_bp.route('/api/practice/end', methods=['POST'])
def end_practice():
    with _with_session() as session:
        engine = get_or_create_engine(session)
        engine.set_mode('NORMAL')
        session.play_cache.clear()
        return jsonify(_build_state_payload(engine=engine, session=session))


@api_bp.route('/api/sim_at_bat', methods=['POST'])
def sim_at_bat():
    with _with_session() as session:
        engine = get_or_create_engine(session)
        outcome = engine.sim_at_bat()
        return jsonify(outcome)


def _resolve_target_roster(team_param: Any, session: SessionState) -> Optional[dict]:
    """Resolves target team roster by DB team_id, team_name, or index."""
    active_rosters = [r for r in [session.home_roster, session.away_roster] if r]
    if not active_rosters:
        get_or_create_engine(session)
        active_rosters = [r for r in [session.home_roster, session.away_roster] if r]

    if team_param is None:
        return session.home_roster
    # Check by team_id
    for r in active_rosters:
        if str(r.get('team_id')) == str(team_param):
            return r
    # Check by team_name
    for r in active_rosters:
        if r.get('team_name', '').lower() == str(team_param).lower():
            return r

    # Match by team lookup
    team = roster_store.get_team(team_param)
    if team:
        for r in active_rosters:
            if r.get('team_name') == team['name']:
                return r

    # Fallback to index
    try:
        idx = int(team_param)
        if 0 <= idx < len(active_rosters):
            return active_rosters[idx]
        if 1 <= idx <= len(active_rosters):
            return active_rosters[idx - 1]
    except (ValueError, TypeError):
        pass

    return None


@api_bp.route('/api/reset', methods=['POST'])
def reset():
    """
    [DEPRECATED] Resets the game state.
    Redundant with POST /api/start_game. Clients should use POST /api/start_game instead.
    """
    data = request.get_json(silent=True) or {}
    try:
        seed = _parse_seed(data)
    except ValueError as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400

    teams = roster_store.get_all_teams()
    with _with_session() as session:
        home_id = data.get('home_team_id') or (session.home_roster.get('team_id') if session.home_roster else (teams[0]['id'] if teams else 1))
        away_id = data.get('away_team_id') or (session.away_roster.get('team_id') if session.away_roster else (teams[1]['id'] if len(teams) > 1 else 2))

        session.home_roster = load_team_roster(home_id)
        session.away_roster = load_team_roster(away_id)

        session.engine = GameEngine(
            session.home_roster,
            session.away_roster,
            home_name=session.home_roster['team_name'],
            away_name=session.away_roster['team_name'],
            seed=seed,
        )
        session.play_cache.clear()
        return jsonify(_build_state_payload(engine=session.engine, session=session))


@api_bp.route('/api/swap_lineup', methods=['POST'])
def swap_lineup():
    data = request.get_json(silent=True) or {}
    team_param = data.get('team')
    pos1 = int(data.get('pos1', 1))
    pos2 = int(data.get('pos2', 2))

    with _with_session() as session:
        engine = session.engine or get_or_create_engine(session)
        roster = _resolve_target_roster(team_param, session)
        if not roster:
            return jsonify({'error': f'Invalid team identifier: {team_param}'}), 400

        if roster.get('team_name') == engine.home_name:
            lineup = engine.home_lineup
        elif roster.get('team_name') == engine.away_name:
            lineup = engine.away_lineup
        else:
            lineup = roster['position_players'][:9]

        if (
            len(lineup) < 2
            or min(pos1, pos2) < 1
            or max(pos1, pos2) > min(9, len(lineup))
        ):
            return jsonify({'error': 'Position index out of range.'}), 400

        lineup[pos1 - 1], lineup[pos2 - 1] = lineup[pos2 - 1], lineup[pos1 - 1]

        # Synchronize batting_order attributes 1..9
        for index, player in enumerate(lineup[:9], start=1):
            if hasattr(player, 'batting_order'):
                player.batting_order = index

        # Keep the roster's starter ordering in sync as well.
        roster_lineup = roster.get('position_players', [])[:9]
        if len(roster_lineup) >= max(pos1, pos2):
            roster_lineup[pos1 - 1], roster_lineup[pos2 - 1] = (
                roster_lineup[pos2 - 1],
                roster_lineup[pos1 - 1],
            )
            for index, player in enumerate(roster_lineup, start=1):
                if hasattr(player, 'batting_order'):
                    player.batting_order = index

        return jsonify({'status': 'swapped', 'team': roster['team_name']})


@api_bp.route('/api/swap_rotation', methods=['POST'])
def swap_rotation():
    data = request.get_json(silent=True) or {}
    team_param = data.get('team')
    pos1 = int(data.get('pos1', 1))
    pos2 = int(data.get('pos2', 2))

    with _with_session() as session:
        roster = _resolve_target_roster(team_param, session)
        if not roster:
            return jsonify({'error': f'Invalid team identifier: {team_param}'}), 400

        rotation = roster['pitchers']['starters']
        if len(rotation) < 2:
            return jsonify({'error': 'Rotation must contain at least 2 starters to swap.'}), 400

        if min(pos1, pos2) < 1 or max(pos1, pos2) > len(rotation):
            return jsonify({'error': 'Rotation index out of range.'}), 400

        rotation[pos1 - 1], rotation[pos2 - 1] = rotation[pos2 - 1], rotation[pos1 - 1]

        # Synchronize active game engine pitcher
        engine = session.engine
        if engine and len(rotation) > 0:
            if roster.get('team_name') == engine.home_name:
                engine.home_pitcher = engine._ensure_player(rotation[0])
                engine.home_pitcher_state = None
            elif roster.get('team_name') == engine.away_name:
                engine.away_pitcher = engine._ensure_player(rotation[0])
                engine.away_pitcher_state = None

        return jsonify({'status': 'swapped', 'team': roster['team_name']})


@api_bp.route('/api/teams', methods=['GET'])
def get_teams():
    """
    Returns all registered teams from SQLite.
    When `include_players=true` or `include_rosters=true`, includes hydrated position players and pitching staff.
    """
    include_players = (
        request.args.get('include_players', '').lower() in ('1', 'true', 'yes')
        or request.args.get('include_rosters', '').lower() in ('1', 'true', 'yes')
    )
    season = int(request.args.get('season', 2026))

    teams = roster_store.get_all_teams()
    teams_payload = []
    for t in teams:
        item = {
            'id': t['id'],
            'name': t['name'],
            'abbreviation': t.get('abbreviation'),
            'strategy_profile': roster_store.get_team_strategy(t['id']).to_dict(),
        }
        if include_players:
            r = load_team_roster(t['id'], season=season)
            item['position_players'] = [
                p.to_dict() if hasattr(p, 'to_dict') else p for p in r['position_players']
            ]
            item['pitchers'] = {
                'starters': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['starters']],
                'bullpen': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['bullpen']],
            }
        teams_payload.append(item)

    return jsonify({
        'status': 'ok',
        'teams': teams_payload,
        'count': len(teams_payload),
    })


@api_bp.route('/api/teams/selection', methods=['GET'])
def get_team_selection():
    """Direct bridge returning all teams with their complete rosters for team selection."""
    season = int(request.args.get('season', 2026))
    teams = roster_store.get_all_teams()
    teams_payload = []
    for t in teams:
        r = load_team_roster(t['id'], season=season)
        teams_payload.append({
            'id': t['id'],
            'name': t['name'],
            'abbreviation': t.get('abbreviation'),
            'strategy_profile': roster_store.get_team_strategy(t['id']).to_dict(),
            'position_players': [
                p.to_dict() if hasattr(p, 'to_dict') else p for p in r['position_players']
            ],
            'pitchers': {
                'starters': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['starters']],
                'bullpen': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['bullpen']],
            },
        })
    return jsonify({
        'status': 'ok',
        'teams': teams_payload,
        'count': len(teams_payload),
    })


@api_bp.route('/api/rosters', methods=['GET'])
def rosters():
    """
    [DEPRECATED / OPTIONAL] Returns active rosters from SQLite.
    Full lineups and pitching rotations are already included directly in GET /api/state.
    """
    team_id = request.args.get('team_id')
    team_name = request.args.get('team') or request.args.get('team_name')
    season = int(request.args.get('season', 2026))

    if team_id or team_name:
        target = team_id or team_name
        r = load_team_roster(target, season=season)
        return jsonify({
            'team_id': r['team_id'],
            'team_name': r['team_name'],
            'season': season,
            'position_players': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['position_players']],
            'pitchers': {
                'starters': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['starters']],
                'bullpen': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['bullpen']],
            }
        })

    teams = roster_store.get_all_teams()
    data = {}
    for t in teams:
        r = load_team_roster(t['id'], season=season)
        data[t['name']] = {
            'team_id': t['id'],
            'position_players': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['position_players']],
            'pitchers': {
                'starters': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['starters']],
                'bullpen': [p.to_dict() if hasattr(p, 'to_dict') else p for p in r['pitchers']['bullpen']],
            }
        }
    return jsonify(data)


@api_bp.route('/api/pitcher_info', methods=['GET'])
def pitcher_info():
    """
    [DEPRECATED] Returns pitcher's profile and evaluated arsenal.
    Orphaned endpoint. The active pitcher's arsenal metrics and max_radius_inches
    are already embedded in gameState.current_pitcher (via GET /api/state).
    """
    pitcher_id = request.args.get('pitcher_id')
    pitcher = None
    if pitcher_id:
        try:
            pitcher = roster_store.get_player(int(pitcher_id))
        except (ValueError, TypeError):
            return jsonify({'status': 'error', 'message': 'Invalid pitcher_id'}), 400
    else:
        with _with_session() as session:
            engine = get_or_create_engine(session)
            pitcher = engine.current_pitcher_obj() if engine else None

    if not pitcher:
        return jsonify({'status': 'error', 'message': 'Pitcher not found'}), 404

    from backend.engine.pitching_engine.pitcher_info import evaluate_pitch_arsenal

    metrics = evaluate_pitch_arsenal(pitcher)
    arsenal_list = [m.to_dict() for m in metrics.values()]

    control = (
        pitcher.get_rating('Control', 75.0)
        if hasattr(pitcher, 'get_rating')
        else 75.0
    )

    return jsonify({
        'status': 'success',
        'pitcher_id': getattr(pitcher, 'id', None),
        'pitcher_name': getattr(pitcher, 'name', 'Pitcher'),
        'control': control,
        'arsenal': arsenal_list,
    })


def _is_debug_routes_enabled() -> bool:
    if current_app.debug or current_app.testing:
        return True
    raw = os.environ.get('ENABLE_DEBUG_ROUTES', '').strip().lower()
    return raw in ('1', 'true', 'yes')


@api_bp.route('/api/debug/hit', methods=['POST'])
def debug_hit():
    """Solve a debug hit from the authoritative PitchingEngine -> Bat -> Fielding pipeline."""
    if not _is_debug_routes_enabled():
        return jsonify({'status': 'error', 'message': 'Not found'}), 404
    payload = request.get_json(silent=True) or {}
    with _with_session() as session:
        engine = get_or_create_engine(session)

        # Targeted (x, y) + launch_angle_deg mode for Mini-Field Picker
        if all(k in payload for k in ('target_x_ft', 'target_y_ft', 'launch_angle_deg')):
            try:
                tx = float(payload['target_x_ft'])
                ty = float(payload['target_y_ft'])
                launch = float(payload['launch_angle_deg'])
                raw_ev = payload.get('exit_velocity_mph')
                ev_override = float(raw_ev) if raw_ev is not None else None
            except (TypeError, ValueError):
                return jsonify({
                    'status': 'error',
                    'message': 'target_x_ft, target_y_ft, launch_angle_deg, and optional exit_velocity_mph must be numbers',
                }), 400

            from backend.engine.game_engine.orchestration.debug_hit import solve_targeted_debug_hit

            result = solve_targeted_debug_hit(
                engine,
                target_x_ft=tx,
                target_y_ft=ty,
                launch_angle_deg=launch,
                exit_velocity_mph=ev_override,
            )
            return jsonify({'status': 'success', **result})

        # Raw physics probe mode only when all 3 explicit numbers are supplied
        if all(k in payload for k in ('exit_velocity_mph', 'launch_angle_deg', 'spray_angle_deg')):
            try:
                ev = float(payload['exit_velocity_mph'])
                launch = float(payload['launch_angle_deg'])
                spray = float(payload['spray_angle_deg'])
            except (TypeError, ValueError):
                return jsonify({
                    'status': 'error',
                    'message': 'exit_velocity_mph, launch_angle_deg, and spray_angle_deg must be numbers',
                }), 400

            from backend.engine.batting_engine.contact.contact_outcome import resolve_contact_outcome
            from backend.engine.game_engine.fielding_logic import ActiveDefense

            defense = engine.get_active_defense() if engine is not None else ActiveDefense.default()
            outcome = resolve_contact_outcome(ev, launch, spray, defense=defense)
            if outcome is None or outcome.get('batted_ball') is None:
                return jsonify({'status': 'error', 'message': 'Unable to solve batted ball trace'}), 400
            return jsonify({
                'status': 'success',
                'call': outcome['call'],
                'description': outcome['description'],
                'batted_ball': outcome['batted_ball'],
            })

        if engine is None:
            return jsonify({'status': 'error', 'message': 'No active game engine available'}), 503

        raw_seed = payload.get('seed')
        seed: int | None = None
        if raw_seed is not None:
            try:
                seed = int(raw_seed)
            except (TypeError, ValueError):
                return jsonify({'status': 'error', 'message': 'seed must be an integer'}), 400

        contact_bias = str(payload.get('contact_bias', 'auto') or 'auto')
        from backend.engine.game_engine.orchestration.debug_hit import simulate_debug_hit

        result = simulate_debug_hit(engine, contact_bias=contact_bias, seed=seed)
        return jsonify({'status': 'success', **result})
