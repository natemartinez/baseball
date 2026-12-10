"""Consolidated End-to-End Pitching Pipeline tests (API telemetry, cross-feature combinations, and scenarios)."""



# F5: API Contract & Telemetry (/api/pitch/throw) (5 tests)
# ============================================================================

def test_f5_api_throw_accepts_timing_tier_and_label(client):
    """F5.1: POST /api/pitch/throw accepts optional timing_tier and timing_label in payload."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        "timing_tier": "PERFECT",
        "timing_label": "PERFECT!",
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.data}"
    data = response.get_json()
    assert data["status"] == "success"


def test_f5_api_throw_returns_full_telemetry_fields(client):
    """F5.2: POST /api/pitch/throw returns complete execution telemetry in response."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        "timing_tier": "GOOD",
        "timing_label": "GOOD",
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200
    data = response.get_json()

    assert "execution" in data, "execution block missing from response"
    exec_data = data["execution"]

    # Verify all 6 mandatory telemetry fields from R4
    required_fields = [
        "ability_tier",
        "timing_tier",
        "timing_label",
        "base_radius_inches",
        "executed_radius_inches",
        "radial_miss_inches",
    ]
    for field in required_fields:
        assert field in exec_data, f"Telemetry field '{field}' missing from execution response"

    assert exec_data["timing_tier"] == "GOOD"
    assert exec_data["timing_label"] == "GOOD"
    assert exec_data["base_radius_inches"] > 0
    assert exec_data["executed_radius_inches"] > 0
    assert exec_data["radial_miss_inches"] >= 0


def test_f5_api_throw_simulation_fallback_when_timing_omitted(client):
    """F5.3: Omitting timing fields falls back to probabilistic simulation roll with telemetry."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        # timing_tier and timing_label omitted
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200
    data = response.get_json()
    exec_data = data["execution"]

    # Valid timing tier must be generated probabilistically
    assert exec_data["timing_tier"] in ["PERFECT", "GOOD", "OKAY", "POOR"]
    assert isinstance(exec_data["timing_label"], str) and len(exec_data["timing_label"]) > 0
    assert exec_data["executed_radius_inches"] > 0


def test_f5_api_throw_rejects_invalid_timing_tier(client):
    """F5.4: POST /api/pitch/throw rejects invalid timing_tier values with HTTP 400."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        "timing_tier": "INVALID_TIER_NAME",
        "timing_label": "HACK!",
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 400, f"Expected 400 for invalid timing_tier, got {response.status_code}"
    data = response.get_json()
    assert "status" in data and data["status"] == "error"


def test_f5_api_throw_preserves_ability_tier_consistency(client):
    """F5.5: Telemetry ability_tier matches the pitcher's active effective command tier."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200
    data = response.get_json()
    ability_tier = data["execution"]["ability_tier"]

    valid_tiers = ["ELITE", "GREAT", "GOOD", "OKAY", "MEDIOCRE", "POOR"]
    assert ability_tier in valid_tiers, f"Unexpected ability_tier: {ability_tier}"


# F5 Boundaries: API Corner Cases & Error Handling (5 tests)
# ============================================================================

def test_f5_b1_empty_payload_safe_handling(client):
    """F5.B1: POST /api/pitch/throw with empty JSON body does not trigger 500 Internal Error."""
    response = client.post("/api/pitch/throw", json={})
    # Must be 200 (AI fallback) or 400 (validation), never 500
    assert response.status_code in (200, 400), f"Unexpected status {response.status_code}: {response.data}"


def test_f5_b2_non_numeric_coordinates_validation(client):
    """F5.B2: Non-numeric target coordinates return HTTP 400 Bad Request."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "target_x": "not_a_number",
        "target_z": 2.50,
    }
    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 400


def test_f5_b3_case_insensitive_timing_tier_normalization(client):
    """F5.B3: timing_tier accepts lowercase 'perfect' and normalizes correctly."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        "timing_tier": "perfect",
        "timing_label": "perfect!",
    }
    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200
    data = response.get_json()
    assert data["execution"]["timing_tier"] == "PERFECT"


def test_f5_b4_pitch_in_flight_concurrency_conflict(client):
    """F5.B4: Attempting to throw a pitch while previous pitch is in flight returns 409 Conflict."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
    }
    # First pitch thrown
    res1 = client.post("/api/pitch/throw", json=payload)
    assert res1.status_code == 200

    # Second pitch thrown immediately without resolve
    res2 = client.post("/api/pitch/throw", json=payload)
    assert res2.status_code == 409, f"Expected 409 Conflict, got {res2.status_code}"


def test_f5_b5_extreme_large_coordinate_values(client):
    """F5.B5: Outrageously huge coordinates (e.g. x=9999.0) are rejected with 400."""
    payload = {
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "target_x": 9999.0,
        "target_z": 9999.0,
    }
    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code in (400, 422), f"Expected 400/422 for extreme coords, got {response.status_code}"


# --- Tier 3: Cross-Feature Combinations ---
import math
import random
import pytest

from backend.engine.game_engine.geometry.gameday_math import (
    get_max_error_radius_inches,
    classify_gameday_zone,
)


def test_f3_combo_poor_pitcher_knuckleball_high_leverage_late_release(pitching_helpers):
    """Combo 1: Poor pitcher throwing Knuckleball under high leverage with late release.
    Combines F1 (ratings/modifiers), F2 (radius scaling), F4 (dispersion), F7 (miss vector).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    # 1. Pitcher rating under stress & KN modifier
    eff_cmd, tier = adj.compute_effective_command(
        base_command=45.0,  # POOR
        pitch_type="KN",    # 1.35x modifier
        pitch_count=75,     # Fatigue
        stamina=50.0,
        composure=35.0,     # Shaky
        consistency=40.0,
        is_leverage=True,
    )
    assert tier == tiers.AbilityTier.POOR
    assert eff_cmd < 40.0

    # 2. Base error radius clamps to max 21.00"
    base_r = get_max_error_radius_inches(eff_cmd)
    assert math.isclose(base_r, 21.00, abs_tol=1e-3)

    # 3. Delivery execution with LATE POOR release
    rng = random.Random(111)
    target_x, target_z = 0.0, 2.00
    delivery = calc.calculate_pitch_delivery(
        target_x=target_x,
        target_z=target_z,
        command_rating=eff_cmd,
        pitch_count=75,
        stamina=50.0,
        timing_tier=tiers.TimingTier.POOR,
        timing_label="LATE • POOR",
        pitch_type="KN",
        rng=rng,
    )

    # Executed radius blooms ~3.75x (21.00 * 3.75 = 78.75)
    assert math.isclose(delivery["executed_radius_inches"], 78.75, abs_tol=0.2)
    # Late miss directional spike into dirt (-Z)
    assert delivery["realized_z"] < target_z
    assert delivery["radial_miss_inches"] <= 78.75 + 0.1


def test_f3_combo_elite_pitcher_slider_perfect_timing(pitching_helpers):
    """Combo 2: Elite pitcher throwing Slider with Perfect release.
    Combines F1 (ratings), F2 (contraction), F4 (center clustering), F7 (reticle).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    eff_cmd, tier = adj.compute_effective_command(
        base_command=95.0,
        pitch_type="SL",    # 1.15x modifier
        pitch_count=15,
        stamina=85.0,
        composure=90.0,
        consistency=85.0,
        is_leverage=False,
    )
    assert tier in (tiers.AbilityTier.ELITE, tiers.AbilityTier.GREAT)
    assert eff_cmd >= 82.0

    base_r = get_max_error_radius_inches(eff_cmd)
    assert base_r <= 4.50

    rng = random.Random(222)
    delivery = calc.calculate_pitch_delivery(
        target_x=0.45,
        target_z=2.20,
        command_rating=eff_cmd,
        pitch_count=15,
        stamina=85.0,
        timing_tier=tiers.TimingTier.PERFECT,
        timing_label="PERFECT!",
        pitch_type="SL",
        rng=rng,
    )

    # Contracted radius: <= 4.50 * 0.52 = ~2.34"
    assert delivery["executed_radius_inches"] <= 2.50
    assert delivery["radial_miss_inches"] <= delivery["executed_radius_inches"] + 0.05
    assert delivery["radial_miss_inches"] < 2.20


def test_f3_combo_mediocre_pitcher_changeup_early_okay_release_lhp(pitching_helpers):
    """Combo 3: LHP Mediocre pitcher throwing Changeup with Early Okay release.
    Combines F1 (ratings), F2 (scaling), F4 (handedness-aware early high/arm-side).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    eff_cmd, tier = adj.compute_effective_command(
        base_command=56.0,
        pitch_type="CH",
        pitch_count=40,
        stamina=65.0,
        composure=60.0,
        consistency=55.0,
        is_leverage=False,
    )
    assert tier in (tiers.AbilityTier.MEDIOCRE, tiers.AbilityTier.OKAY)

    target_x, target_z = 0.0, 2.50
    rng = random.Random(333)
    delivery = calc.calculate_pitch_delivery(
        target_x=target_x,
        target_z=target_z,
        command_rating=eff_cmd,
        pitch_count=40,
        stamina=65.0,
        timing_tier=tiers.TimingTier.OKAY,
        timing_label="EARLY • OKAY",
        pitcher_hand="L",
        pitch_type="CH",
        rng=rng,
    )

    # LHP early miss sails high (+dz) and arm-side (+dx for LHP)
    dx = delivery["realized_x"] - target_x
    dz = delivery["realized_z"] - target_z
    assert dz > 0, f"Early release must sail high: dz={dz}"
    assert dx > 0, f"Early release for LHP must sail arm-side (+X): dx={dx}"


def test_f3_combo_great_pitcher_fatigued_2sfb_high_leverage_good_timing(pitching_helpers):
    """Combo 4: Great pitcher fatigued throwing 2SFB under high leverage with Good timing.
    Combines F1 (fatigue demotion), F2 (identity scaling), F5 (telemetry agreement).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    eff_cmd, tier = adj.compute_effective_command(
        base_command=86.0,  # GREAT
        pitch_type="2SFB",  # 1.02x modifier
        pitch_count=90,     # Heavy fatigue
        stamina=72.0,
        composure=70.0,
        consistency=75.0,
        is_leverage=True,
    )
    # Fatigue drops effective command into GOOD tier
    assert tier == tiers.AbilityTier.GOOD
    assert 70.0 <= eff_cmd < 80.0

    base_r = get_max_error_radius_inches(eff_cmd)
    delivery = calc.calculate_pitch_delivery(
        target_x=-0.35,
        target_z=2.10,
        command_rating=eff_cmd,
        pitch_count=90,
        stamina=72.0,
        timing_tier=tiers.TimingTier.GOOD,
        timing_label="GOOD",
        pitch_type="2SFB",
    )

    # Executed radius equals base radius for GOOD timing
    assert math.isclose(delivery["executed_radius_inches"], base_r, rel_tol=1e-3)


def test_f3_combo_good_pitcher_curveball_late_poor_dirt(pitching_helpers):
    """Combo 5: Good pitcher throwing Curveball with Late Poor timing into the dirt.
    Combines F1 (difficulty modifier), F2 (POOR bloom), F4 (dirt miss), zone classification.
    """
    tiers = pitching_helpers.get_tiers_module()
    calc = pitching_helpers.get_calculations_module()

    target_x, target_z = 0.0, 1.80  # Low target
    delivery = calc.calculate_pitch_delivery(
        target_x=target_x,
        target_z=target_z,
        command_rating=75.0,
        pitch_count=35,
        stamina=75.0,
        timing_tier=tiers.TimingTier.POOR,
        timing_label="LATE • POOR",
        pitch_type="CB",
        rng=random.Random(555),
    )

    # Pitch spikes below rulebook zone bottom (< 1.50 ft)
    assert delivery["realized_z"] < 1.50
    zone = classify_gameday_zone(delivery["realized_x"], delivery["realized_z"])
    assert zone in ("CHASE", "WASTE"), f"Spiked curveball expected CHASE/WASTE, got {zone}"


def test_f3_combo_elite_pitcher_cutter_100_pitches_perfect_timing(pitching_helpers):
    """Combo 6: Elite pitcher at 100 pitches throwing Cutter with Perfect timing.
    Combines F1 (deep fatigue), F2 (PERFECT contraction overcomes fatigue widening).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    eff_cmd, _ = adj.compute_effective_command(
        base_command=92.0,
        pitch_type="CUT",
        pitch_count=100,
        stamina=80.0,
        composure=85.0,
        consistency=80.0,
    )
    base_r = get_max_error_radius_inches(eff_cmd)

    delivery = calc.calculate_pitch_delivery(
        target_x=0.40,
        target_z=3.00,
        command_rating=eff_cmd,
        pitch_count=100,
        stamina=80.0,
        timing_tier=tiers.TimingTier.PERFECT,
        timing_label="PERFECT!",
        pitch_type="CUT",
    )

    # Perfect contraction contracts the fatigued base radius down by ~0.52x
    assert delivery["executed_radius_inches"] < base_r
    assert math.isclose(delivery["executed_radius_inches"] / base_r, 0.52, rel_tol=0.05)


def test_f3_combo_poor_pitcher_splitter_early_okay_rhp(pitching_helpers):
    """Combo 7: RHP Poor pitcher throwing Splitter with Early Okay timing.
    Combines F1 (SPL 1.25x), F2 (OKAY 1.97x), F4 (RHP high and arm-side).
    """
    tiers = pitching_helpers.get_tiers_module()
    calc = pitching_helpers.get_calculations_module()

    target_x, target_z = 0.0, 2.50
    delivery = calc.calculate_pitch_delivery(
        target_x=target_x,
        target_z=target_z,
        command_rating=48.0,
        pitch_count=50,
        timing_tier=tiers.TimingTier.OKAY,
        timing_label="EARLY • OKAY",
        pitcher_hand="R",
        pitch_type="SPL",
        rng=random.Random(777),
    )

    # RHP early miss: dz > 0 (high), dx < 0 (arm-side)
    assert delivery["realized_z"] > target_z
    assert delivery["realized_x"] < target_x


def test_f3_combo_interactive_delivery_to_api_roundtrip(client, pitching_helpers):
    """Combo 8: Interactive UI mechanic charging roundtrips through API throw endpoint.
    Combines F6 (press-and-release charging), F5 (API contract), F2 & F7 (telemetry validation).
    """
    # 1. User holds THROW button for 990ms (within 950-1050ms sweet spot)
    tier, label = pitching_helpers.evaluate_charging_timing(hold_time_ms=990.0, target_sweet_spot_ms=1000.0)
    assert tier == "PERFECT"
    assert label == "PERFECT!"

    # 2. Dispatch payload with timing locked by interactive mechanic
    payload = {
        "selection_mode": "user",
        "pitch_name": "Slider",
        "pitch_intent": "CHASE",
        "target_zone": "chase-away",
        "target_x": 1.05,
        "target_z": 2.20,
        "timing_tier": tier,
        "timing_label": label,
    }

    response = client.post("/api/pitch/throw", json=payload)
    assert response.status_code == 200
    data = response.get_json()
    exec_data = data["execution"]

    # 3. Telemetry matches user interaction
    assert exec_data["timing_tier"] == "PERFECT"
    assert exec_data["timing_label"] == "PERFECT!"
    # Contracted radius matches base * 0.52
    assert math.isclose(
        exec_data["executed_radius_inches"] / exec_data["base_radius_inches"],
        0.52,
        rel_tol=0.05,
    )


# --- Tier 4: Real-World Scenarios ---
import math
import random
import pytest

from backend.engine.game_engine.geometry.gameday_math import (
    get_max_error_radius_inches,
)


def test_f4_scenario_ace_shutdown_inning(pitching_helpers):
    """Scenario 1: Ace shutdown inning (3 consecutive outs, low pitch count, ELITE ability tier).
    Simulates an elite starter dominating a frame with tight command and minimal radial miss.
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    ace_command = 93.0
    ace_stamina = 85.0
    ace_composure = 90.0

    # 3-batter inning: sequence of 9 pitches
    pitch_sequence = [
        # Batter 1: 3 pitches
        ("4SFB", 0.0, 2.5, tiers.TimingTier.PERFECT, "PERFECT!"),
        ("SL", 0.4, 2.2, tiers.TimingTier.GOOD, "GOOD"),
        ("4SFB", -0.4, 3.2, tiers.TimingTier.PERFECT, "PERFECT!"),
        # Batter 2: 3 pitches
        ("CH", 0.0, 1.8, tiers.TimingTier.GOOD, "GOOD"),
        ("4SFB", 0.3, 2.8, tiers.TimingTier.PERFECT, "PERFECT!"),
        ("SL", 0.5, 1.9, tiers.TimingTier.PERFECT, "PERFECT!"),
        # Batter 3: 3 pitches
        ("4SFB", 0.0, 2.5, tiers.TimingTier.GOOD, "GOOD"),
        ("CB", 0.0, 1.6, tiers.TimingTier.PERFECT, "PERFECT!"),
        ("4SFB", 0.0, 3.4, tiers.TimingTier.PERFECT, "PERFECT!"),
    ]

    rng = random.Random(4001)

    for i, (pitch_type, tx, tz, timing, label) in enumerate(pitch_sequence):
        pitch_num = i + 1
        eff_cmd, tier = adj.compute_effective_command(
            base_command=ace_command,
            pitch_type=pitch_type,
            pitch_count=pitch_num,
            stamina=ace_stamina,
            composure=ace_composure,
            consistency=85.0,
            is_leverage=False,
        )

        # Ace remains in ELITE, GREAT, or GOOD (for secondary breaking balls like CB) tier throughout the shutdown inning
        assert tier in (tiers.AbilityTier.ELITE, tiers.AbilityTier.GREAT, tiers.AbilityTier.GOOD)
        assert eff_cmd >= 75.0

        delivery = calc.calculate_pitch_delivery(
            target_x=tx,
            target_z=tz,
            command_rating=eff_cmd,
            pitch_count=pitch_num,
            stamina=ace_stamina,
            timing_tier=timing,
            timing_label=label,
            pitch_type=pitch_type,
            rng=rng,
        )

        # Executed radius remains sharp (< 5.30")
        assert delivery["executed_radius_inches"] <= 5.30
        # Ace executes with minimal radial miss
        assert delivery["radial_miss_inches"] <= 4.50


def test_f4_scenario_bases_loaded_high_leverage_jam(pitching_helpers):
    """Scenario 2: High-leverage bases loaded jam (3-2 full count, 2 outs).
    Tests composure stress, dynamic shift in simulation distribution, and delivery under pressure.
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()
    calc = pitching_helpers.get_calculations_module()

    base_cmd = 78.0  # GOOD pitcher
    stamina = 75.0
    pitch_count = 65

    # 1. Neutral state
    cmd_neutral, tier_neutral = adj.compute_effective_command(
        base_command=base_cmd,
        pitch_type="4SFB",
        pitch_count=pitch_count,
        stamina=stamina,
        composure=50.0,
        consistency=60.0,
        is_leverage=False,
    )

    # 2. Bases loaded high leverage state
    cmd_jam, tier_jam = adj.compute_effective_command(
        base_command=base_cmd,
        pitch_type="4SFB",
        pitch_count=pitch_count,
        stamina=stamina,
        composure=50.0,
        consistency=60.0,
        is_leverage=True,
    )

    # Leverage stress reduces effective command
    assert cmd_jam < cmd_neutral

    # 3. Simulation distribution shifts towards OKAY / POOR
    dist_neutral = calc.get_simulation_timing_distribution(
        ability_tier=tier_neutral.value if hasattr(tier_neutral, "value") else tier_neutral,
        composure=50.0,
        consistency=60.0,
        pitch_count=pitch_count,
        stamina=stamina,
        is_leverage=False,
    )
    dist_jam = calc.get_simulation_timing_distribution(
        ability_tier=tier_jam.value if hasattr(tier_jam, "value") else tier_jam,
        composure=50.0,
        consistency=60.0,
        pitch_count=pitch_count,
        stamina=stamina,
        is_leverage=True,
    )

    miss_prob_neutral = dist_neutral["OKAY"] + dist_neutral["POOR"]
    miss_prob_jam = dist_jam["OKAY"] + dist_jam["POOR"]
    assert miss_prob_jam > miss_prob_neutral, "Jam situation must increase miss probability"


def test_f4_scenario_starter_fatigue_deterioration_multi_inning(pitching_helpers):
    """Scenario 3: Starter running out of gas (fatigue progression from pitch 15 to 105).
    Verifies gradual widening of reticle and degradation of ability tier over pitch count.
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()

    base_cmd = 84.0  # GREAT tier starter
    stamina = 75.0
    composure = 75.0
    consistency = 75.0

    milestones = [15, 50, 80, 105]
    results = []

    for pc in milestones:
        eff_cmd, tier = adj.compute_effective_command(
            base_command=base_cmd,
            pitch_type="4SFB",
            pitch_count=pc,
            stamina=stamina,
            composure=composure,
            consistency=consistency,
        )
        base_r = get_max_error_radius_inches(eff_cmd)
        results.append((pc, eff_cmd, tier, base_r))

    # Milestones verification:
    # Pitch 15: Fresh (GREAT tier, base_r ~1.4")
    assert results[0][2] == tiers.AbilityTier.GREAT
    # Pitch 50: Settled (GREAT tier)
    assert results[1][2] == tiers.AbilityTier.GREAT
    # Pitch 80: Past stamina (Degrades to GOOD tier, base_r > 2.0")
    assert results[2][1] < results[1][1]
    # Pitch 105: Fatigued (Degrades further to GOOD, OKAY or MEDIOCRE)
    assert results[3][1] < results[2][1]
    assert results[3][2] in (tiers.AbilityTier.GOOD, tiers.AbilityTier.OKAY, tiers.AbilityTier.MEDIOCRE)

    # Reticle radius must monotonically widen
    for i in range(len(results) - 1):
        assert results[i][3] <= results[i + 1][3], (
            f"Reticle at pitch {results[i][0]} ({results[i][3]}\") "
            f"should be <= pitch {results[i+1][0]} ({results[i+1][3]}\")"
        )


def test_f4_scenario_tactical_arsenal_rotation_at_bat(pitching_helpers):
    """Scenario 4: Tactical 6-pitch at-bat sequence with dynamic difficulty adaptation.
    Re-evaluates effective command per pitch based on pitch type modifiers (4SFB, SL, 2SFB, CB, CH, KN).
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()

    base_cmd = 80.0
    stamina = 80.0

    at_bat_pitches = [
        ("4SFB", 1.00),
        ("SL", 1.15),
        ("2SFB", 1.02),
        ("CB", 1.20),
        ("CH", 1.08),
        ("KN", 1.35),
    ]

    commands = {}
    for pitch, mod in at_bat_pitches:
        eff_cmd, _ = adj.compute_effective_command(
            base_command=base_cmd,
            pitch_type=pitch,
            pitch_count=45,
            stamina=stamina,
            composure=75.0,
            consistency=75.0,
        )
        commands[pitch] = eff_cmd

    # Fastball has highest effective command, Knuckleball has lowest
    assert commands["4SFB"] > commands["2SFB"] > commands["CH"] > commands["SL"] > commands["CB"] > commands["KN"]


def test_f4_scenario_interactive_user_gameplay_at_bat_via_api(client, pitching_helpers):
    """Scenario 5: Full at-bat with interactive user timing via API.
    Simulates 3 consecutive pitches with user release timing, state resolution, and telemetry checks.
    """
    # Pitch 1: Fastball to heart with PERFECT release
    p1_tier, p1_label = pitching_helpers.evaluate_charging_timing(1000.0, 1000.0)
    res1 = client.post("/api/pitch/throw", json={
        "selection_mode": "user",
        "pitch_name": "4-Seam Fastball",
        "pitch_intent": "STRIKE",
        "target_zone": "heart",
        "target_x": 0.0,
        "target_z": 2.50,
        "timing_tier": p1_tier,
        "timing_label": p1_label,
    })
    assert res1.status_code == 200
    p1_data = res1.get_json()
    assert p1_data["execution"]["timing_tier"] == "PERFECT"

    # Resolve Pitch 1 (Called strike)
    resolve1 = client.post("/api/pitch/resolve", json={"batter_decision": "TAKE"})
    assert resolve1.status_code == 200

    # Pitch 2: Slider chasing away with EARLY • GOOD release
    p2_tier, p2_label = pitching_helpers.evaluate_charging_timing(890.0, 1000.0)
    res2 = client.post("/api/pitch/throw", json={
        "selection_mode": "user",
        "pitch_name": "Slider",
        "pitch_intent": "CHASE",
        "target_zone": "chase-away",
        "target_x": 1.05,
        "target_z": 2.20,
        "timing_tier": p2_tier,
        "timing_label": p2_label,
    })
    assert res2.status_code == 200
    p2_data = res2.get_json()
    assert p2_data["execution"]["timing_tier"] == "GOOD"

    # Resolve Pitch 2 (Swinging strike)
    resolve2 = client.post("/api/pitch/resolve", json={"batter_decision": "SWING"})
    assert resolve2.status_code == 200

    # Pitch 3: Curveball with LATE • POOR release (spiked)
    p3_tier, p3_label = pitching_helpers.evaluate_charging_timing(1450.0, 1000.0)
    res3 = client.post("/api/pitch/throw", json={
        "selection_mode": "user",
        "pitch_name": "Curveball",
        "pitch_intent": "WASTE",
        "target_zone": "chase-low",
        "target_x": 0.0,
        "target_z": 1.15,
        "timing_tier": p3_tier,
        "timing_label": p3_label,
    })
    assert res3.status_code == 200
    p3_data = res3.get_json()
    assert p3_data["execution"]["timing_tier"] == "POOR"
    assert p3_data["execution"]["executed_radius_inches"] > p1_data["execution"]["executed_radius_inches"]

    # Resolve Pitch 3 (Batter takes ball)
    resolve3 = client.post("/api/pitch/resolve", json={"batter_decision": "TAKE"})
    assert resolve3.status_code == 200


def test_f4_scenario_bullpen_reliever_leverage_entry(pitching_helpers):
    """Scenario 6: Bullpen reliever enters with RISP in late inning.
    Lower stamina (35) degrades rapidly, but high composure (85) maintains command in early pitches.
    """
    tiers = pitching_helpers.get_tiers_module()
    adj = pitching_helpers.get_adjusted_ratings_module()

    reliever_cmd = 80.0
    reliever_stamina = 35.0  # Bullpen profile
    reliever_composure = 85.0

    # Pitch 5: Reliever is sharp, holding runners in check
    cmd_p5, tier_p5 = adj.compute_effective_command(
        base_command=reliever_cmd,
        pitch_type="4SFB",
        pitch_count=5,
        stamina=reliever_stamina,
        composure=reliever_composure,
        consistency=75.0,
        is_leverage=True,
    )
    assert tier_p5 in (tiers.AbilityTier.GREAT, tiers.AbilityTier.GOOD)

    # Pitch 45: Reliever pushed beyond bullpen capacity (45 pitches on 35 stamina)
    cmd_p45, tier_p45 = adj.compute_effective_command(
        base_command=reliever_cmd,
        pitch_type="4SFB",
        pitch_count=45,
        stamina=reliever_stamina,
        composure=reliever_composure,
        consistency=75.0,
        is_leverage=True,
    )

    # Fatigue rapidly degrades reliever's effective command
    assert cmd_p45 < cmd_p5 - 8.0
    assert tier_p45 in (tiers.AbilityTier.OKAY, tiers.AbilityTier.MEDIOCRE, tiers.AbilityTier.POOR)
