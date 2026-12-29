import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from backend.engine.pitching_engine import PitchingEngine  # noqa: E402
from backend.engine.pitching_engine.pitcher_info.pitch_tunneling import (  # noqa: E402
    TUNNEL_COMMAND_BONUS,
    TUNNEL_EFFECTIVENESS_BONUS,
    detect_pitch_tunneling,
    resolve_tunnel_bonuses,
)
from backend.engine.models.player import Player  # noqa: E402


def make_pitcher_data():
    return {
        "id": 901,
        "name": "Tunnel Ace",
        "ratings": {"Control": 85, "Stamina": 90, "Composure": 80, "Consistency": 80},
        "arsenal": [
            {
                "id": "4SFB",
                "name": "4-Seam Fastball",
                "category": "Fastball",
                "velocity_mph": 96.0,
                "spin_rpm": 2500,
                "command": 85.0,
                "break_rating": 85.0,
                "horizontal_break_in": -6.0,
                "induced_vertical_break_in": 16.0,
                "tunnel_partners": ["SWP"],
            },
            {
                "id": "SWP",
                "name": "Sweeper",
                "category": "Breaking",
                "velocity_mph": 84.0,
                "spin_rpm": 2700,
                "command": 82.0,
                "break_rating": 90.0,
                "horizontal_break_in": 16.0,
                "induced_vertical_break_in": 4.0,
                "tunnel_partners": ["4SFB"],
            },
        ],
    }


def make_batter_data():
    return {
        "id": 902,
        "name": "Tunnel Batter",
        "ratings": {"Contact": 75, "Power": 75, "Eye": 75},
    }


def test_detect_pitch_tunneling_matches_deterministic_partner_sequence():
    lookup = lambda name: {"4SFB": {"id": "4SFB"}, "SWP": {"id": "SWP"}}.get(name)
    result = detect_pitch_tunneling(
        "Sweeper",
        pitch_sequence=["4SFB"],
        tunnel_partners=["4SFB"],
        pitch_lookup=lookup,
    )
    assert result["is_tunneled"] is True
    assert result["previous_pitch_id"] == "4SFB"

    non_tunnel = detect_pitch_tunneling(
        "Sweeper",
        pitch_sequence=["CURVE"],
        tunnel_partners=["4SFB"],
        pitch_lookup=lookup,
    )
    assert non_tunnel["is_tunneled"] is False


def test_resolve_tunnel_bonuses_scales_with_star_effectiveness():
    high = resolve_tunnel_bonuses(True, 100.0)
    assert high["tunnel_strength"] == 1.0
    assert high["tunnel_command_bonus"] == TUNNEL_COMMAND_BONUS
    assert high["tunnel_effectiveness_bonus"] == TUNNEL_EFFECTIVENESS_BONUS

    neutral = resolve_tunnel_bonuses(True, 80.0)
    assert neutral["tunnel_strength"] == 0.0
    assert neutral["tunnel_command_bonus"] == 0.0
    assert neutral["tunnel_effectiveness_bonus"] == 0.0

    low = resolve_tunnel_bonuses(True, 50.0)
    assert low["tunnel_strength"] == -1.0
    assert low["tunnel_command_bonus"] == -TUNNEL_COMMAND_BONUS
    assert low["tunnel_effectiveness_bonus"] == -TUNNEL_EFFECTIVENESS_BONUS

    non_tunneled = resolve_tunnel_bonuses(False, 100.0)
    assert non_tunneled["tunnel_strength"] == 0.0


def test_engine_applies_star_scaled_tunnel_bonus_after_tunnel_partner():
    engine = PitchingEngine(
        Player.from_dict(make_pitcher_data()),
        Player.from_dict(make_batter_data()),
        rng=random.Random(7),
    )
    delivery = engine.execute_pitch(
        balls=0,
        strikes=0,
        selection_mode="user",
        pitch_name="Sweeper",
        target_zone="heart",
        timing_tier="GOOD",
        pitch_effectiveness=90.0,
        pitch_sequence=["4SFB"],
    )
    assert delivery["is_tunneled"] is True
    assert delivery["tunnel_strength"] == 0.5
    assert delivery["tunnel_command_bonus"] == TUNNEL_COMMAND_BONUS * 0.5
    assert delivery["tunnel_effectiveness_bonus"] == TUNNEL_EFFECTIVENESS_BONUS * 0.5
    assert delivery["base_pitch_effectiveness"] == 90.0
    assert delivery["pitch_effectiveness"] == 93.0

    non_tunneled = engine.execute_pitch(
        balls=0,
        strikes=0,
        selection_mode="user",
        pitch_name="Sweeper",
        target_zone="heart",
        timing_tier="GOOD",
        pitch_effectiveness=90.0,
        pitch_sequence=["CURVE"],
    )
    assert non_tunneled["is_tunneled"] is False
    assert non_tunneled["tunnel_command_bonus"] == 0.0
    assert non_tunneled["tunnel_effectiveness_bonus"] == 0.0
    assert non_tunneled["pitch_effectiveness"] == 90.0


def test_engine_low_star_tunnel_penalty_and_clamp():
    engine = PitchingEngine(
        Player.from_dict(make_pitcher_data()),
        Player.from_dict(make_batter_data()),
        rng=random.Random(11),
    )
    delivery = engine.execute_pitch(
        balls=0,
        strikes=0,
        selection_mode="user",
        pitch_name="Sweeper",
        target_zone="heart",
        timing_tier="GOOD",
        pitch_effectiveness=50.0,
        pitch_sequence=["4SFB"],
    )
    assert delivery["is_tunneled"] is True
    assert delivery["tunnel_strength"] == -1.0
    assert delivery["tunnel_command_bonus"] == -TUNNEL_COMMAND_BONUS
    assert delivery["tunnel_effectiveness_bonus"] == -TUNNEL_EFFECTIVENESS_BONUS
    assert delivery["pitch_effectiveness"] == 44.0
    assert delivery["base_pitch_effectiveness"] == 50.0
