"""Shared fixtures for tests/simulation/game_flow/."""

import pytest
from backend.engine.game_engine import BatterReactionContext


class DeferredController:
    """A controller that pauses the flow until a reaction is submitted."""

    def __init__(self):
        self.context = None

    def choose_reaction(self, context: BatterReactionContext):
        self.context = context
        return None


@pytest.fixture
def deferred_controller_cls():
    """Returns DeferredController class for orchestration tests."""
    return DeferredController
