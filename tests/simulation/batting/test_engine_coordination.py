import subprocess
import sys

from backend.engine.ai.batting import BatterStrategy, CpuSwingPlanner
import backend.engine.ai.batting.swing_decision as sd
from backend.engine.batting_engine import (
    Bat,
    BatContactResult,
    BatSpec,
    BattingEngine,
    BatterActivity,
    BatterInstanceManager,
    InGameBatterRatings,
    SwingInput,
)
import backend.engine.batting_engine.batter_info as bi
import backend.engine.batting_engine.contact as ct


def test_engine_coordination_and_subpackage_alignment():
    assert bi.BatterInstanceManager is BatterInstanceManager
    assert bi.InGameBatterRatings is InGameBatterRatings
    assert sd.BatterStrategy is BatterStrategy
    assert callable(ct.resolve_contact_outcome)
    assert Bat is not None
    assert BatSpec is not None
    assert SwingInput is not None
    assert BatContactResult is not None
    assert CpuSwingPlanner is not None
    assert BattingEngine is not None
    assert BatterActivity is not None


def test_batting_engine_does_not_eagerly_import_ai_package():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import backend.engine.batting_engine; assert 'backend.engine.ai' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

