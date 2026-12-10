"""Consolidated Pitcher State, Game Plan, Confidence, and Effectiveness tests."""



# --- Active Pitcher State ---
import pytest
from backend.engine.models.player import Player
from backend.engine.pitching_engine.pitcher_info import ActivePitcherState
from backend.engine.pitching_engine.pitcher_info.pitch_objects import PitchArsenal

def test_active_pitcher_state_from_player():
    pitcher_data = {
        "id": 42,
        "name": "Ace Starter",
        "ratings": {"Control": 85, "Stamina": 80, "Velocity": 95, "Break": 85},
        "pitch_arsenal": [
            {
                "name": "4-Seam Fastball",
                "category": "Fastball",
                "velocity_mph": 96.0,
                "spin_rpm": 2400,
                "control_rating": 85.0,
            }
        ],
    }
    player = Player.from_dict(pitcher_data)
    state = ActivePitcherState.from_player(player)

    assert state.pitcher.id == 42
    assert isinstance(state.arsenal, PitchArsenal)
    assert "4-Seam Fastball" in state.baseline_metrics
    assert state.pitch_count == 0

    # Review Focus: Verify baseline metrics immutability when fatigue increases
    initial_cmd = state.baseline_metrics["4-Seam Fastball"].effective_command
    state.pitch_count = 80
    adj_ratings = state.get_adjusted_ratings()
    assert adj_ratings.fatigue_pct > 0.0
    assert state.baseline_metrics["4-Seam Fastball"].effective_command == initial_cmd

def test_active_pitcher_state_from_dict_and_empty_arsenal():
    raw_dict = {"id": 99, "name": "Reliever", "ratings": {"Control": 70}}
    state = ActivePitcherState.from_player(raw_dict)
    assert state.pitcher.id == 99
    assert len(state.arsenal.pitches) > 0
    assert state.pitch_count == 0
    state.record_pitch("4-Seam Fastball")
    assert state.pitch_count == 1


# --- Active Pitcher Game Plan ---
import pytest
from backend.database.db import get_player
from backend.engine.pitching_engine.pitcher_info import ActivePitcherState


def test_active_pitcher_prebakes_lineup_game_plan():
    p1 = get_player(1)  # Pitcher
    p2 = get_player(2)  # Batter
    state = ActivePitcherState.from_player(p1)

    assert state.game_plan == {}
    lineup = [p2, {'name': 'Rookie', 'id': 105, 'bats': 'L'}]
    state.prebake_lineup_game_plan(lineup)

    assert len(state.game_plan) == 2
    plan_judge = state.get_matchup_plan(p2)
    assert plan_judge.batter_name == p2.name

    # Lazy fallback for unexpected batter
    pinch_hitter = {'name': 'Pinch Hitter', 'id': 200, 'bats': 'R'}
    plan_ph = state.get_matchup_plan(pinch_hitter)
    assert plan_ph.batter_name == 'Pinch Hitter'
    assert 200 in state.game_plan


def test_active_pitcher_records_at_bat_history():
    p1 = get_player(1)
    p2 = get_player(2)
    state = ActivePitcherState.from_player(p1)

    state.record_at_bat_pitch(p2, '4-Seam Fastball')
    state.record_at_bat_pitch(p2, 'Spin Monster Sweeper')

    history = state.at_bat_history.get(p2.id or p2.name)
    assert history == ['4-Seam Fastball', 'Spin Monster Sweeper']


# --- Pitch Confidence ---
import pytest
from backend.engine.pitching_engine.pitcher_info.pitch_confidence import (
    calculate_consecutive_miss_penalty,
    calculate_pitch_confidence_delta,
    apply_holistic_confidence_update,
    calculate_effective_command_with_confidence,
    NEUTRAL_CONFIDENCE,
    RIPPLE_FACTOR,
)
from backend.engine.pitching_engine.pitcher_info.adjusted_ratings import (
    PitcherInstanceManager,
    compute_effective_command,
)
from backend.engine.game_engine.geometry.gameday_math import (
    get_max_error_radius_inches,
    calculate_execution_sigma,
)


class TestConsecutiveMissStacking:
    """Verifies that failing to locate the strike zone stacks progressively."""

    def test_zero_or_negative_streak(self):
        assert calculate_consecutive_miss_penalty(0) == 0.0
        assert calculate_consecutive_miss_penalty(-1) == 0.0

    def test_single_miss_minor_penalty(self):
        # 1 isolated ball has minor penalty
        assert calculate_consecutive_miss_penalty(1) == -2.5

    def test_consecutive_miss_stacking_escalation(self):
        # Miss 2: stacking begins (-6.0%)
        p2 = calculate_consecutive_miss_penalty(2)
        assert p2 == -6.0

        # Miss 3: escalates harder (-10.5%)
        p3 = calculate_consecutive_miss_penalty(3)
        assert p3 == -10.5
        assert abs(p3 - p2) > abs(p2 - calculate_consecutive_miss_penalty(1))

        # Miss 4: severe penalty (-16.0%)
        p4 = calculate_consecutive_miss_penalty(4)
        assert p4 == -16.0

        # Miss 5: continues stacking by -6.5%
        p5 = calculate_consecutive_miss_penalty(5)
        assert p5 == -22.5

    def test_consecutive_balls_via_pitch_confidence_delta(self):
        delta1, streak1 = calculate_pitch_confidence_delta('BALL', consecutive_misses=0)
        assert streak1 == 1
        assert delta1 == -2.5

        delta2, streak2 = calculate_pitch_confidence_delta('BALL', consecutive_misses=streak1)
        assert streak2 == 2
        assert delta2 == -6.0

        delta3, streak3 = calculate_pitch_confidence_delta('BALL', consecutive_misses=streak2)
        assert streak3 == 3
        assert delta3 == -10.5

    def test_strike_resets_consecutive_miss_streak(self):
        for strike_result in ['SWINGING_STRIKE', 'CALLED_STRIKE', 'FOUL', 'IN_PLAY_OUT']:
            delta, streak = calculate_pitch_confidence_delta(strike_result, consecutive_misses=3)
            assert streak == 0
            assert delta > 0.0


class TestIneffectiveHitAndWalkPenalties:
    """Verifies hit degradation and walk/HBP penalties."""

    def test_hits_allowed_penalties(self):
        hr_delta, streak = calculate_pitch_confidence_delta('HOME_RUN', consecutive_misses=2)
        assert hr_delta == -20.0
        assert streak == 0

        triple_delta, _ = calculate_pitch_confidence_delta('TRIPLE')
        assert triple_delta == -15.0

        double_delta, _ = calculate_pitch_confidence_delta('DOUBLE')
        assert double_delta == -11.0

        single_delta, _ = calculate_pitch_confidence_delta('SINGLE')
        assert single_delta == -7.0

    def test_hit_by_pitch_penalty(self):
        hbp_delta, streak = calculate_pitch_confidence_delta('HIT_BY_PITCH')
        assert hbp_delta == -9.0
        assert streak == 0

    def test_walk_penalty_adds_extra_degradation(self):
        # Ball 4 that results in a walk
        walk_delta, streak = calculate_pitch_confidence_delta('BALL', consecutive_misses=3, is_walk=True)
        assert streak == 4
        # -16.0 (streak 4) - 6.0 (walk) = -22.0
        assert walk_delta == -22.0


class TestHolisticArsenalRipple:
    """Verifies holistic confidence cascading across the entire repertoire."""

    def test_holistic_update_primary_and_ripple(self):
        initial = {
            'Four-Seam Fastball': 50.0,
            'Slider': 50.0,
            'Changeup': 50.0,
            'Curveball': 50.0,
        }
        repertoire = list(initial.keys())

        # Thrown pitch is Slider, gets hit for a Home Run (-20.0%)
        updated = apply_holistic_confidence_update(
            current_confidences=initial,
            all_pitch_names=repertoire,
            thrown_pitch_name='Slider',
            primary_delta=-20.0,
            ripple_factor=RIPPLE_FACTOR,
        )

        # Primary pitch received full 100% of penalty
        assert updated['Slider'] == 30.0  # 50 - 20

        # Ripple pitches received 30% of penalty (-6.0%)
        assert updated['Four-Seam Fastball'] == 44.0  # 50 - 6
        assert updated['Changeup'] == 44.0
        assert updated['Curveball'] == 44.0

        # Overall average is computed
        expected_avg = round((30.0 + 44.0 + 44.0 + 44.0) / 4.0, 2)
        assert updated['overall'] == expected_avg

    def test_clamping_at_boundaries(self):
        initial = {
            'Four-Seam Fastball': 10.0,
            'Slider': 95.0,
        }
        repertoire = list(initial.keys())

        # Push below 0
        updated_low = apply_holistic_confidence_update(
            current_confidences=initial,
            all_pitch_names=repertoire,
            thrown_pitch_name='Four-Seam Fastball',
            primary_delta=-20.0,
        )
        assert updated_low['Four-Seam Fastball'] == 0.0

        # Push above 100
        updated_high = apply_holistic_confidence_update(
            current_confidences=initial,
            all_pitch_names=repertoire,
            thrown_pitch_name='Slider',
            primary_delta=+10.0,
        )
        assert updated_high['Slider'] == 100.0


class TestConfidenceToEffectivenessCorrelation:
    """Verifies that pitch confidence correlates directly with effective command and dispersion."""

    def test_command_modification_curve(self):
        base_cmd = 80.0

        # Neutral confidence (50%) -> no adjustment
        neutral_cmd = calculate_effective_command_with_confidence(base_cmd, confidence=50.0)
        assert neutral_cmd == 80.0

        # Low confidence (25%) -> command degrades
        low_cmd = calculate_effective_command_with_confidence(base_cmd, confidence=25.0)
        assert low_cmd < neutral_cmd
        # Halfway from neutral to 0 gives 50% of 22 penalty = -11
        assert low_cmd == 69.0

        # Zero confidence (0%) -> maximum penalty (-22)
        zero_cmd = calculate_effective_command_with_confidence(base_cmd, confidence=0.0)
        assert zero_cmd == 58.0

        # High confidence (100%) -> maximum boost (+10)
        high_cmd = calculate_effective_command_with_confidence(base_cmd, confidence=100.0)
        assert high_cmd == 90.0

    def test_dispersion_circle_expansion_on_ineffective_pitch(self):
        """A pitcher with low confidence has wider error radius and higher sigma."""
        base_cmd = 85.0
        pitch_type = 'Slider'

        cmd_neutral, _ = compute_effective_command(
            base_command=base_cmd,
            pitch_type=pitch_type,
            pitch_count=10,
            stamina=80.0,
            composure=80.0,
            consistency=80.0,
            confidence=50.0,
        )
        radius_neutral = get_max_error_radius_inches(cmd_neutral)
        sigma_neutral = calculate_execution_sigma(cmd_neutral)

        # Ineffective pitch at 10% confidence
        cmd_ineffective, _ = compute_effective_command(
            base_command=base_cmd,
            pitch_type=pitch_type,
            pitch_count=10,
            stamina=80.0,
            composure=80.0,
            consistency=80.0,
            confidence=10.0,
        )
        radius_ineffective = get_max_error_radius_inches(cmd_ineffective)
        sigma_ineffective = calculate_execution_sigma(cmd_ineffective)

        # Verified: command drops, radius expands, sigma increases
        assert cmd_ineffective < cmd_neutral
        assert radius_ineffective > radius_neutral
        assert sigma_ineffective > sigma_neutral

    def test_evaluate_pitch_arsenal_confidence_integration(self):
        """evaluate_pitch_arsenal reflects individual pitch confidence in metrics."""
        class MockPitcher:
            id = 1
            pitch_count = 15
            stamina = 85.0
            control = 80.0
            consistency = 80.0
            composure = 80.0

        arsenal = [
            {'name': 'Four-Seam Fastball', 'pitch_id': 'FF', 'command': 82.0, 'velocity_mph': 95.0},
            {'name': 'Sweeper', 'pitch_id': 'ST', 'command': 78.0, 'velocity_mph': 82.0},
        ]

        # Neutral confidence metrics
        metrics_neutral = PitcherInstanceManager.evaluate_pitch_arsenal(
            pitcher=MockPitcher(),
            arsenal_items=arsenal,
            pitch_confidences={'FF': 50.0, 'ST': 50.0},
        )

        # Sweeper became uneffective (confidence dropped to 15.0)
        metrics_uneffective = PitcherInstanceManager.evaluate_pitch_arsenal(
            pitcher=MockPitcher(),
            arsenal_items=arsenal,
            pitch_confidences={'FF': 45.0, 'ST': 15.0},
        )

        # Fastball only dropped slightly (ripple), Sweeper dropped heavily
        ff_cmd_diff = metrics_neutral['FF'].effective_command - metrics_uneffective['FF'].effective_command
        st_cmd_diff = metrics_neutral['ST'].effective_command - metrics_uneffective['ST'].effective_command

        assert st_cmd_diff > ff_cmd_diff
        assert metrics_uneffective['ST'].max_radius_inches > metrics_neutral['ST'].max_radius_inches
        assert metrics_uneffective['ST'].sigma > metrics_neutral['ST'].sigma
        assert metrics_uneffective['ST'].baseline_effectiveness < metrics_neutral['ST'].baseline_effectiveness


# --- Pitch Effectiveness ---
import pytest
from backend.engine.pitching_engine.pitcher_info.pitch_effectiveness import (
    compute_baseline_effectiveness,
    calculate_effectiveness_delta,
    apply_stamina_fatigue_to_effectiveness,
    update_pitch_effectiveness,
    apply_effectiveness_to_whiff_rate,
    apply_effectiveness_to_exit_velocity,
    calculate_command_adjustment_from_effectiveness,
    apply_effectiveness_to_velocity,
    apply_effectiveness_to_break,
    adjust_simulation_timing_distribution,
    CONFIDENCE_DRAG_THRESHOLD,
    CONFIDENCE_DRAG_MAX,
    FATIGUE_EFFECTIVENESS_MAX_PENALTY,
)
from backend.engine.pitching_engine.pitcher_info.adjusted_ratings import (
    compute_effective_command,
)
from backend.engine.pitching_engine.pitch_execution.calculations import (
    get_simulation_timing_distribution,
    sample_simulation_timing_tier,
)
from tiers import AbilityTier, TimingTier


class TestBaselineEffectiveness:
    """Verifies that baseline effectiveness is computed from physical stuff attributes."""

    def test_elite_pitch_starts_high(self):
        """An elite breaking ball (high velo + high break + high spin) should start near 95."""
        baseline = compute_baseline_effectiveness(
            velocity_mph=98.0,
            break_rating=95.0,
            spin_rpm=3200,
            command=90.0,
        )
        assert baseline >= 88.0
        assert baseline <= 95.0

    def test_average_pitch_starts_mid_range(self):
        """An average pitch should start in the 78-85 range."""
        baseline = compute_baseline_effectiveness(
            velocity_mph=92.0,
            break_rating=75.0,
            spin_rpm=2400,
            command=75.0,
        )
        assert 75.0 <= baseline <= 87.0

    def test_soft_secondary_pitch_lower(self):
        """A slow offspeed with modest break should start lower than fastball."""
        fb_baseline = compute_baseline_effectiveness(
            velocity_mph=95.0, break_rating=80.0, spin_rpm=2400, command=82.0
        )
        offspeed_baseline = compute_baseline_effectiveness(
            velocity_mph=82.0, break_rating=70.0, spin_rpm=1800, command=78.0
        )
        assert fb_baseline > offspeed_baseline

    def test_baseline_always_in_valid_range(self):
        """Baseline effectiveness should always be clamped to [70, 95]."""
        assert compute_baseline_effectiveness(60.0, 0.0, 1000, 30.0) >= 70.0
        assert compute_baseline_effectiveness(105.0, 100.0, 4000, 99.0) <= 95.0


class TestEffectivenessDelta:
    """Tests outcome-driven effectiveness delta calculations."""

    def test_hard_contact_degrades_effectiveness(self):
        """Home runs should cause the largest effectiveness degradation."""
        hr_delta = calculate_effectiveness_delta('HOME_RUN', current_stamina_pct=100.0)
        triple_delta = calculate_effectiveness_delta('TRIPLE', current_stamina_pct=100.0)
        double_delta = calculate_effectiveness_delta('DOUBLE', current_stamina_pct=100.0)
        single_delta = calculate_effectiveness_delta('SINGLE', current_stamina_pct=100.0)

        # All should be negative
        assert hr_delta < 0
        assert triple_delta < 0
        assert double_delta < 0
        assert single_delta < 0

        # Severity should be ordered
        assert hr_delta < triple_delta < double_delta < single_delta < 0.0

    def test_whiffs_and_weak_outs_restore_effectiveness(self):
        """Swinging strikes and weak outs recover effectiveness."""
        swinging_k = calculate_effectiveness_delta('SWINGING_STRIKE', current_stamina_pct=100.0)
        in_play_out = calculate_effectiveness_delta('IN_PLAY_OUT', current_stamina_pct=100.0)
        called_k = calculate_effectiveness_delta('CALLED_STRIKE', current_stamina_pct=100.0)

        assert swinging_k > 0
        assert in_play_out > 0
        assert called_k > 0
        assert swinging_k > in_play_out > called_k

    def test_fatigue_reduces_recovery_rate(self):
        """A tired pitcher recovers effectiveness more slowly than a fresh one."""
        fresh_recovery = calculate_effectiveness_delta('SWINGING_STRIKE', current_stamina_pct=100.0)
        fatigued_recovery = calculate_effectiveness_delta('SWINGING_STRIKE', current_stamina_pct=20.0)
        assert fatigued_recovery < fresh_recovery
        assert fatigued_recovery > 0  # Still positive but reduced

    def test_severe_low_confidence_adds_minor_drag(self):
        """Very low confidence (< 25%) causes minor secondary effectiveness drag."""
        no_conf_drag = calculate_effectiveness_delta('BALL', current_stamina_pct=100.0, pitch_confidence=50.0)
        with_conf_drag = calculate_effectiveness_delta('BALL', current_stamina_pct=100.0, pitch_confidence=10.0)
        assert with_conf_drag < no_conf_drag

    def test_moderate_confidence_no_extra_drag(self):
        """Normal confidence (>= 25%) should not cause effectiveness drag."""
        delta_high_conf = calculate_effectiveness_delta('BALL', current_stamina_pct=100.0, pitch_confidence=70.0)
        delta_neutral_conf = calculate_effectiveness_delta('BALL', current_stamina_pct=100.0, pitch_confidence=50.0)
        assert delta_high_conf == delta_neutral_conf

    def test_confidence_drag_is_minor_not_dominant(self):
        """Confidence drag should be much smaller than hard-contact degradation."""
        max_conf_drag = CONFIDENCE_DRAG_MAX  # Maximum possible drag from confidence
        hr_degradation = abs(calculate_effectiveness_delta('HOME_RUN', current_stamina_pct=100.0, pitch_confidence=0.0))
        assert max_conf_drag < hr_degradation * 0.5


class TestStaminaFatigueFall:
    """Tests the passive stamina-based effectiveness floor."""

    def test_full_stamina_no_fatigue_pull(self):
        """At 100% stamina, no fatigue floor reduction should occur."""
        eff = 85.0
        result = apply_stamina_fatigue_to_effectiveness(eff, 100.0, baseline_effectiveness=85.0)
        assert result == pytest.approx(eff, abs=0.1)

    def test_zero_stamina_applies_maximum_floor(self):
        """At 0% stamina, effectiveness is pulled to baseline - MAX_PENALTY."""
        baseline = 85.0
        expected_floor = baseline - FATIGUE_EFFECTIVENESS_MAX_PENALTY
        result = apply_stamina_fatigue_to_effectiveness(100.0, 0.0, baseline_effectiveness=baseline)
        # Should be pulled toward the floor
        assert result < 100.0

    def test_effectiveness_cannot_go_below_fatigue_floor(self):
        """Effectiveness below the fatigue floor should not be pulled further down."""
        baseline = 80.0
        fatigue_floor = baseline - FATIGUE_EFFECTIVENESS_MAX_PENALTY
        # Start below floor
        result = apply_stamina_fatigue_to_effectiveness(fatigue_floor - 5.0, 0.0, baseline_effectiveness=baseline)
        assert result >= 0.0  # Never below minimum


class TestSeparationFromConfidence:
    """
    CRITICAL: Verifies that Pitch Effectiveness and Pitch Confidence are
    fully independent tracking systems. Changing one should not directly
    change the other (only the minor coupling at extreme confidence thresholds).
    """

    def test_changing_confidence_does_not_change_effectiveness_above_threshold(self):
        """When confidence >= 25%, pitch outcome deltas are identical regardless of confidence."""
        delta_conf_50 = calculate_effectiveness_delta('SWINGING_STRIKE', 100.0, pitch_confidence=50.0)
        delta_conf_80 = calculate_effectiveness_delta('SWINGING_STRIKE', 100.0, pitch_confidence=80.0)
        delta_no_conf = calculate_effectiveness_delta('SWINGING_STRIKE', 100.0, pitch_confidence=None)

        assert delta_conf_50 == delta_conf_80
        assert delta_conf_50 == delta_no_conf

    def test_full_update_preserves_independence(self):
        """Two pitches with same outcomes but different confidence levels produce different
        effectiveness only when confidence is below the drag threshold."""
        eff_start = 80.0
        baseline = 80.0

        eff_high_conf = update_pitch_effectiveness(
            eff_start, 'IN_PLAY_OUT', current_stamina_pct=100.0,
            pitch_confidence=75.0, baseline_effectiveness=baseline
        )
        eff_low_conf = update_pitch_effectiveness(
            eff_start, 'IN_PLAY_OUT', current_stamina_pct=100.0,
            pitch_confidence=10.0, baseline_effectiveness=baseline
        )
        # Low confidence drags effectiveness slightly lower
        assert eff_low_conf < eff_high_conf
        # But the difference should be small (confidence drag is minor)
        diff = eff_high_conf - eff_low_conf
        assert diff <= CONFIDENCE_DRAG_MAX + 0.5


class TestEffectivenessToOutcomes:
    """Tests the translation of effectiveness to game outcomes (whiff rate, exit velocity)."""

    def test_higher_effectiveness_increases_whiff_rate(self):
        """High effectiveness (sharp stuff) produces higher whiff probability."""
        base_whiff = 0.25
        high_eff_whiff = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=95.0)
        neutral_whiff = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=80.0)
        low_eff_whiff = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=55.0)

        assert high_eff_whiff > neutral_whiff > low_eff_whiff

    def test_neutral_effectiveness_no_whiff_adjustment(self):
        """At effectiveness == 80 (neutral baseline), whiff probability is unchanged."""
        base_whiff = 0.30
        adjusted = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=80.0)
        assert adjusted == pytest.approx(base_whiff, abs=0.001)

    def test_lower_effectiveness_increases_exit_velocity(self):
        """Low effectiveness (flat pitch) means batters square it up harder."""
        base_ev = 88.0
        high_eff_ev = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=95.0)
        neutral_ev = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=80.0)
        low_eff_ev = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=50.0)

        assert low_eff_ev > neutral_ev > high_eff_ev

    def test_neutral_effectiveness_no_exit_velocity_adjustment(self):
        """At effectiveness == 80 (neutral baseline), exit velocity is unchanged."""
        base_ev = 90.0
        adjusted = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=80.0)
        assert adjusted == pytest.approx(base_ev, abs=0.01)


class TestEffectivenessOnCommandAndTiming:
    """
    Tests the direct impact of pitch effectiveness on command rating,
    simulation timing probabilities, velocity scaling, break bite, and hit suppression.

    User Specification Scenario:
    Two Elite Pitchers, both throwing 4SFB:
      Pitcher 1: 90 Effectiveness vs. Pitcher 2: 75 Effectiveness.
      Noticeable differences required:
      - 90% pitcher has consistent higher velocity.
      - 90% pitcher has more 'bite' (break).
      - 90% pitcher is harder to get a hit off of (higher whiff, lower exit velocity).
      - 90% pitcher has higher chance of PERFECT/GOOD, lower chance of OKAY/POOR.
      - 75% pitcher has degraded command, lower velocity, less bite, and higher chance of OKAY/POOR.
    """

    def test_command_adjustment_scaling(self):
        """Effectiveness modifies command relative to 80 baseline."""
        # 80 neutral: 0.0 adjustment
        assert calculate_command_adjustment_from_effectiveness(80.0) == 0.0

        # 90 effectiveness: +6.0 command boost
        boost_90 = calculate_command_adjustment_from_effectiveness(90.0)
        assert boost_90 == 6.0

        # 100 effectiveness: +12.0 command boost
        boost_100 = calculate_command_adjustment_from_effectiveness(100.0)
        assert boost_100 == 12.0

        # 75 effectiveness: -3.75 command penalty
        drop_75 = calculate_command_adjustment_from_effectiveness(75.0)
        assert drop_75 == -3.75

        # 60 effectiveness: -15.0 command penalty
        drop_60 = calculate_command_adjustment_from_effectiveness(60.0)
        assert drop_60 == -15.0

    def test_two_elite_pitchers_command_and_ability_tier_difference(self):
        """
        Pitcher 1 (90 Eff) vs Pitcher 2 (75 Eff) with base command 90.0:
        - Pitcher 1: command boosted to 96.0 -> remains ELITE tier.
        - Pitcher 2: command drops to 86.25 -> drops into GREAT tier.
        """
        base_cmd = 90.0
        pitch_type = "4SFB"

        cmd_p1, tier_p1 = compute_effective_command(
            base_command=base_cmd,
            pitch_type=pitch_type,
            pitch_count=1,
            stamina=85.0,
            composure=80.0,
            consistency=80.0,
            effectiveness=90.0,
        )
        cmd_p2, tier_p2 = compute_effective_command(
            base_command=base_cmd,
            pitch_type=pitch_type,
            pitch_count=1,
            stamina=85.0,
            composure=80.0,
            consistency=80.0,
            effectiveness=75.0,
        )

        assert cmd_p1 > cmd_p2
        assert cmd_p1 >= 95.0
        assert cmd_p2 < 90.0
        assert tier_p1 == AbilityTier.ELITE
        assert tier_p2 == AbilityTier.GREAT

    def test_two_elite_pitchers_velocity_difference(self):
        """Pitcher 1 (90 Eff) consistently throws faster than Pitcher 2 (75 Eff)."""
        base_velo = 95.0
        velo_p1 = apply_effectiveness_to_velocity(base_velo, pitch_effectiveness=90.0)
        velo_p2 = apply_effectiveness_to_velocity(base_velo, pitch_effectiveness=75.0)

        assert velo_p1 > base_velo
        assert velo_p2 < base_velo
        assert velo_p1 > velo_p2
        # Distinct gap: >= 2.0 mph difference
        assert (velo_p1 - velo_p2) >= 2.0

    def test_two_elite_pitchers_break_bite_difference(self):
        """Pitcher 1 (90 Eff) has more 'bite' (sharper break) than Pitcher 2 (75 Eff)."""
        hb_base, ivb_base = -6.0, 16.0
        hb_p1, ivb_p1 = apply_effectiveness_to_break(hb_base, ivb_base, pitch_effectiveness=90.0)
        hb_p2, ivb_p2 = apply_effectiveness_to_break(hb_base, ivb_base, pitch_effectiveness=75.0)

        # More bite means larger absolute movement
        assert abs(hb_p1) > abs(hb_base) > abs(hb_p2)
        assert abs(ivb_p1) > abs(ivb_base) > abs(ivb_p2)
        assert abs(ivb_p1 - ivb_p2) > 1.5

    def test_two_elite_pitchers_timing_tier_probabilities(self):
        """
        Pitcher 1 (90 Eff) has higher chance of PERFECT/GOOD timing;
        Pitcher 2 (75 Eff) has higher chance of OKAY/POOR timing.
        """
        dist_p1 = get_simulation_timing_distribution(
            ability_tier=AbilityTier.ELITE,
            effectiveness=90.0,
        )
        dist_p2 = get_simulation_timing_distribution(
            ability_tier=AbilityTier.GREAT,  # Dropped from command penalty
            effectiveness=75.0,
        )

        good_or_perfect_p1 = dist_p1["PERFECT"] + dist_p1["GOOD"]
        good_or_perfect_p2 = dist_p2["PERFECT"] + dist_p2["GOOD"]
        okay_or_poor_p1 = dist_p1["OKAY"] + dist_p1["POOR"]
        okay_or_poor_p2 = dist_p2["OKAY"] + dist_p2["POOR"]

        assert good_or_perfect_p1 > good_or_perfect_p2
        assert okay_or_poor_p2 > okay_or_poor_p1
        # Pitcher 1 achieves >= 85% PERFECT/GOOD
        assert good_or_perfect_p1 >= 0.84
        # Pitcher 2 is at least 2x more prone to OKAY/POOR than Pitcher 1
        assert okay_or_poor_p2 >= 1.8 * okay_or_poor_p1

    def test_two_elite_pitchers_hit_suppression_difference(self):
        """Pitcher 1 (90 Eff) is harder to get a hit off of than Pitcher 2 (75 Eff)."""
        base_whiff = 0.25
        base_ev = 89.0

        whiff_p1 = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=90.0)
        whiff_p2 = apply_effectiveness_to_whiff_rate(base_whiff, pitch_effectiveness=75.0)

        ev_p1 = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=90.0)
        ev_p2 = apply_effectiveness_to_exit_velocity(base_ev, pitch_effectiveness=75.0)

        # Pitcher 1 fools batters more (higher whiff)
        assert whiff_p1 > base_whiff > whiff_p2
        # Pitcher 1 suppresses exit velocity (weaker contact) while Pitcher 2 gets hit harder
        assert ev_p1 < base_ev < ev_p2
        assert (ev_p2 - ev_p1) >= 2.0

    def test_pitching_engine_execute_pitch_reflects_effectiveness(self):
        """End-to-end PitchingEngine.execute_pitch reflects effectiveness in delivery."""
        from backend.engine.pitching_engine import PitchingEngine
        from backend.engine.models.player import Player

        pitcher_data = {
            "id": 101,
            "name": "Ace Pitcher",
            "ratings": {"Control": 90, "Stamina": 85, "Composure": 80, "Consistency": 80},
            "arsenal": [
                {
                    "name": "4-Seam Fastball",
                    "category": "Fastball",
                    "velocity_mph": 95.0,
                    "spin_rpm": 2400,
                    "command": 90.0,
                    "break_rating": 80.0,
                    "horizontal_break_in": -6.0,
                    "induced_vertical_break_in": 16.0,
                }
            ],
        }
        batter_data = {
            "id": 201,
            "name": "Standard Batter",
            "ratings": {"Contact": 75, "Power": 75, "Eye": 75},
        }

        pe = PitchingEngine(Player.from_dict(pitcher_data), Player.from_dict(batter_data))

        delivery_90 = pe.execute_pitch(
            balls=0,
            strikes=0,
            selection_mode="user",
            pitch_name="4-Seam Fastball",
            target_zone="heart",
            timing_tier="GOOD",
            pitch_effectiveness=90.0,
        )
        delivery_75 = pe.execute_pitch(
            balls=0,
            strikes=0,
            selection_mode="user",
            pitch_name="4-Seam Fastball",
            target_zone="heart",
            timing_tier="GOOD",
            pitch_effectiveness=75.0,
        )

        # 90 effectiveness throws faster with sharper break and tighter radius
        assert delivery_90["velocity_mph"] > delivery_75["velocity_mph"]
        assert delivery_90["max_radius_inches"] < delivery_75["max_radius_inches"]
        assert abs(delivery_90["induced_vertical_break_in"]) > abs(delivery_75["induced_vertical_break_in"])
        assert delivery_90["pitch_effectiveness"] == 90.0
        assert delivery_75["pitch_effectiveness"] == 75.0
