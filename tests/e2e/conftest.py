"""
Pytest configuration for End-to-End (E2E) HTTP Tracer Bullet tests.
Uses a session-scoped Flask app so roster_store.warmup() runs once per test run.
"""

import pytest
from backend.api.app import create_app


@pytest.fixture(scope="session")
def e2e_app():
    """Session-scoped Flask app using the warmed-up mlb.db."""
    app = create_app()
    app.config.update({"TESTING": True})
    return app


@pytest.fixture
def e2e_client(e2e_app):
    """Fresh Flask test client per E2E test."""
    return e2e_app.test_client()
