"""
Application factory for Flask backend with CORS, session manager, auto-seed, and blueprint registration.
"""

import os
import sqlite3
from typing import List, Union

from flask import Flask
from flask_cors import CORS

from backend.api.routes import api_bp
from backend.api.sessions import SessionManager
import backend.database.db as db_module
from backend.database.roster_store import roster_store
from backend.database.seed import is_seed_current, run_seed


DEFAULT_DEV_CORS_ORIGINS: List[str] = [
    'http://localhost:8081',
    'http://127.0.0.1:8081',
]


def parse_bool_env(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable accepting 1/true/yes and 0/false/no."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    normalized = raw.strip().lower()
    if normalized in ('1', 'true', 'yes'):
        return True
    if normalized in ('0', 'false', 'no'):
        return False
    return default


def resolve_cors_origins() -> Union[str, List[str]]:
    """Resolve allowed CORS origins from CORS_ORIGINS env var, defaulting to local dev origins."""
    raw = os.environ.get('CORS_ORIGINS', '').strip()
    if not raw:
        return list(DEFAULT_DEV_CORS_ORIGINS)
    if raw == '*':
        return '*'
    origins = [origin.strip() for origin in raw.split(',') if origin.strip()]
    return origins or list(DEFAULT_DEV_CORS_ORIGINS)


def parse_positive_int_env(name: str, default: int) -> int:
    """Parse a positive integer env var, returning default when missing or invalid."""
    raw = os.environ.get(name, '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def parse_positive_float_env(name: str, default: float) -> float:
    """Parse a positive float env var, returning default when missing or invalid."""
    raw = os.environ.get(name, '').strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _database_has_rosters() -> bool:
    db_path = db_module.DB_PATH
    if not db_path.exists():
        return False
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute('SELECT COUNT(*) FROM teams').fetchone()
            return bool(row and int(row[0]) > 0)
    except sqlite3.Error:
        return False


def _needs_database_seed() -> bool:
    db_path = db_module.DB_PATH
    if not db_path.exists():
        return True
    if not _database_has_rosters():
        return True
    try:
        return not is_seed_current(season=2026)
    except Exception:
        return True


def _ensure_database_seeded() -> None:
    if not parse_bool_env('AUTO_SEED', True):
        return
    if not _needs_database_seed():
        return
    fresh = db_module.DB_PATH.exists()
    try:
        run_seed(fresh=fresh)
    except Exception as exc:
        raise RuntimeError(
            f'Failed to auto-seed database at {db_module.DB_PATH}. '
            'Run `python backend/database/seed.py --fresh` or set AUTO_SEED=0 for pre-seeded read-only deployments.'
        ) from exc


def create_app() -> Flask:
    app = Flask(__name__)
    app.config['DEBUG'] = parse_bool_env('FLASK_DEBUG', False)
    app.extensions['session_manager'] = SessionManager(
        max_sessions=parse_positive_int_env('MAX_SESSIONS', 500),
        ttl_seconds=parse_positive_float_env('SESSION_TTL_SECONDS', 7200.0),
    )

    _ensure_database_seeded()

    # Eagerly warm up in-memory roster store so live routes make zero SQL queries
    roster_store.warmup()

    CORS(
        app,
        resources={
            r'/*': {
                'origins': resolve_cors_origins(),
                'allow_headers': ['Content-Type', 'X-Session-Id'],
            }
        },
    )
    app.register_blueprint(api_bp)

    return app


if __name__ == '__main__':
    app = create_app()
    app.run(
        debug=parse_bool_env('FLASK_DEBUG', False),
        port=int(os.environ.get('PORT', '5050')),
        host=os.environ.get('HOST', '0.0.0.0'),
    )
