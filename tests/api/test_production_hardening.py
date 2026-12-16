"""Tests for production hardening: debug route gate, CORS origins, and auto-seed."""

import sqlite3
from unittest.mock import patch

from backend.api.app import create_app


def test_debug_hit_returns_404_when_disabled(monkeypatch):
    monkeypatch.delenv('ENABLE_DEBUG_ROUTES', raising=False)
    monkeypatch.delenv('FLASK_DEBUG', raising=False)
    app = create_app()
    assert app.debug is False
    assert app.testing is False

    client = app.test_client()
    res = client.post('/api/debug/hit', json={})
    assert res.status_code == 404


def test_debug_hit_enabled_by_env_var(monkeypatch):
    monkeypatch.setenv('ENABLE_DEBUG_ROUTES', '1')
    monkeypatch.delenv('FLASK_DEBUG', raising=False)
    app = create_app()
    client = app.test_client()
    res = client.post('/api/debug/hit', json={'seed': 42})
    assert res.status_code == 200
    assert res.get_json()['status'] == 'success'


def test_cors_allows_configured_origin_and_session_header(monkeypatch):
    monkeypatch.setenv('CORS_ORIGINS', 'https://play.example.com, https://staging.example.com')
    app = create_app()
    client = app.test_client()

    preflight = client.options(
        '/api/state',
        headers={
            'Origin': 'https://play.example.com',
            'Access-Control-Request-Method': 'GET',
            'Access-Control-Request-Headers': 'Content-Type, X-Session-Id',
        },
    )
    assert preflight.headers.get('Access-Control-Allow-Origin') == 'https://play.example.com'
    allow_headers = (preflight.headers.get('Access-Control-Allow-Headers') or '').lower()
    assert 'x-session-id' in allow_headers


def test_cors_defaults_to_dev_origins_not_wildcard(monkeypatch):
    monkeypatch.delenv('CORS_ORIGINS', raising=False)
    app = create_app()
    client = app.test_client()

    res_dev = client.get('/api/health', headers={'Origin': 'http://localhost:8081'})
    assert res_dev.headers.get('Access-Control-Allow-Origin') == 'http://localhost:8081'

    res_other = client.get('/api/health', headers={'Origin': 'https://evil.example.com'})
    assert res_other.headers.get('Access-Control-Allow-Origin') is None


def test_auto_seed_runs_when_database_missing(tmp_path, monkeypatch):
    temp_db = tmp_path / 'fresh.db'
    monkeypatch.delenv('AUTO_SEED', raising=False)
    monkeypatch.setattr('backend.database.db.DB_PATH', temp_db)
    monkeypatch.setattr('backend.database.seed.DB_PATH', temp_db)

    from backend.database.roster_store import roster_store

    roster_store.clear()
    try:
        app = create_app()
        assert app is not None
        assert temp_db.exists()
        with sqlite3.connect(temp_db) as conn:
            team_count = conn.execute('SELECT COUNT(*) FROM teams').fetchone()[0]
        assert team_count >= 2
    finally:
        roster_store.clear()


def test_auto_seed_opt_out_skips_seeding(tmp_path, monkeypatch):
    temp_db = tmp_path / 'missing.db'
    monkeypatch.setenv('AUTO_SEED', '0')
    monkeypatch.setattr('backend.database.db.DB_PATH', temp_db)

    with patch('backend.api.app.run_seed') as mock_seed, patch(
        'backend.api.app.roster_store.warmup'
    ) as mock_warmup:
        create_app()
        mock_seed.assert_not_called()
        mock_warmup.assert_called_once()
