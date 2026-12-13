"""
CPU Swing Planner.

Translates batter ratings, pitch shape/effectiveness, and count/approach
context into a `SwingInput` that drives the unified `Bat.resolve_swing`
swept-cylinder solver.
"""

import random
from typing import Any, Dict, Optional

from backend.engine.batting_engine.bat import (
    BALL_RADIUS_FT,
    Bat,
    SwingInput,
    bat_radius_at,
)
from backend.engine.batting_engine.batter_info.batters import InGameBatterRatings
from backend.engine.pitching_engine.pitch_execution.pitch_shape import (
    build_pitch_shape,
    whiff_shape_adjustment,
)
from backend.engine.pitching_engine.pitcher_info.pitch_effectiveness import (
    apply_effectiveness_to_whiff_rate,
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sanitize_delivery_for_bat(delivery: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Returns a shallow copy of `delivery` with numeric fields safe for `Bat.resolve_swing`."""
    raw = dict(delivery or {})
    if raw.get("realized_x") is None:
        raw["realized_x"] = 0.0
    if raw.get("realized_z") is None:
        raw["realized_z"] = 2.5
    if raw.get("pitch_effectiveness") is None:
        raw["pitch_effectiveness"] = 80.0
    if raw.get("velocity_mph") is None:
        raw["velocity_mph"] = 93.0
    if raw.get("release_speed_mph") is None:
        raw["release_speed_mph"] = raw["velocity_mph"]
    if raw.get("horizontal_break_in") is None:
        raw["horizontal_break_in"] = 0.0
    if raw.get("induced_vertical_break_in") is None:
        raw["induced_vertical_break_in"] = 0.0
    return raw


class CpuSwingPlanner:
    """Plans a `SwingInput` for an AI batter from calibrated tier probabilities."""

    def __init__(
        self,
        ratings: InGameBatterRatings,
        bat: Bat,
        rng: Optional[random.Random] = None,
    ) -> None:
        self.ratings = ratings
        self.bat = bat
        self.rng = rng or random

    def compute_tier_probabilities(
        self,
        delivery: Dict[str, Any],
        *,
        balls: int = 0,
        strikes: int = 0,
        approach_mode: str = "AUTO",
    ) -> Dict[str, float]:
        """Returns normalized probabilities for ('WHIFF', 'BARREL', 'BAD_CONTACT')."""
        clean = sanitize_delivery_for_bat(delivery)
        zone_category = str(clean.get("realized_zone_cat", "SHADOW")).upper()
        is_strike = bool(clean.get("is_strike", False))
        pitch_category = str(clean.get("pitch_category", "Fastball"))
        velocity = float(clean.get("velocity_mph", 93.0) or 93.0)
        pitch_effectiveness = float(clean.get("pitch_effectiveness", 80.0) or 80.0)
        shape = build_pitch_shape(clean)

        base = {"Fastball": 0.23, "Breaking": 0.34, "OffSpeed": 0.28}.get(
            pitch_category, 0.20
        )
        contact_adj = (50.0 - self.ratings.effective_contact) * 0.0030

        zone_adj = 0.0
        if zone_category in ("CHASE", "WASTE"):
            zone_adj = 0.17
        elif zone_category == "HEART":
            zone_adj = -0.10
        elif not is_strike:
            zone_adj = 0.05

        effectiveness_adj = (
            apply_effectiveness_to_whiff_rate(base, pitch_effectiveness) - base
        )
        velocity_adj = (velocity - 93.0) * 0.004
        movement_adj = whiff_shape_adjustment(shape)

        mode = (approach_mode or "AUTO").upper()
        approach_adj = 0.0
        if mode == "CONTACT":
            approach_adj = -0.05
        elif mode == "AGGRESSIVE":
            approach_adj = 0.03
        elif mode == "PATIENT":
            approach_adj = -0.01

        two_strike_adj = -0.02 if strikes == 2 else 0.0
        raw_whiff = (
            base
            + contact_adj
            + zone_adj
            + effectiveness_adj
            + velocity_adj
            + movement_adj
            + approach_adj
            + two_strike_adj
        )
        whiff_prob = _clamp(raw_whiff, 0.05, 0.72)

        # Barrel probability scales with contact, vision, power, zone, and approach.
        contact_u = _clamp(self.ratings.effective_contact, 0.0, 100.0) / 100.0
        vision_u = _clamp(self.ratings.vision, 0.0, 100.0) / 100.0
        power_u = _clamp(self.ratings.power, 0.0, 100.0) / 100.0

        zone_barrel = (
            0.025
            if zone_category == "HEART"
            else (-0.030 if zone_category in ("CHASE", "WASTE") else 0.0)
        )
        eff_barrel = (80.0 - pitch_effectiveness) * 0.0006
        approach_barrel = (
            0.020
            if mode == "AGGRESSIVE"
            else (-0.020 if mode == "CONTACT" else 0.0)
        )
        two_strike_barrel = -0.015 if strikes == 2 else 0.0

        raw_barrel = (
            0.030
            + 0.035 * contact_u
            + 0.025 * vision_u
            + 0.045 * power_u
            + zone_barrel
            + eff_barrel
            + approach_barrel
            + two_strike_barrel
        )
        max_barrel = max(0.0, 1.0 - whiff_prob - 0.05)
        barrel_prob = _clamp(raw_barrel, 0.01 if max_barrel >= 0.01 else 0.0, max_barrel)
        bad_contact_prob = max(0.0, 1.0 - whiff_prob - barrel_prob)

        return {
            "WHIFF": whiff_prob,
            "BARREL": barrel_prob,
            "BAD_CONTACT": bad_contact_prob,
        }

    def plan_swing(
        self,
        delivery: Dict[str, Any],
        *,
        actual_zone_name: str = "heart",
        balls: int = 0,
        strikes: int = 0,
        approach_mode: str = "AUTO",
        pitcher_hand: str = "R",
    ) -> SwingInput:
        """Rolls a contact tier and samples a `SwingInput` verified against `self.bat`."""
        clean = sanitize_delivery_for_bat(delivery)
        probs = self.compute_tier_probabilities(
            clean,
            balls=balls,
            strikes=strikes,
            approach_mode=approach_mode,
        )

        roll = self.rng.random()
        if roll < probs["WHIFF"]:
            tier = "WHIFF"
        elif roll < probs["WHIFF"] + probs["BARREL"]:
            tier = "BARREL"
        else:
            tier = "BAD_CONTACT"

        realized_x = float(clean["realized_x"])
        realized_z = float(clean["realized_z"])
        mode = (approach_mode or "AUTO").upper()
        power_u = _clamp(self.ratings.power, 0.0, 100.0) / 100.0

        base_charge = 0.40 + 0.55 * power_u
        if mode == "AGGRESSIVE":
            base_charge += 0.10
        elif mode == "CONTACT" or strikes == 2:
            base_charge -= 0.12
        charge = _clamp(base_charge + self.rng.gauss(0.0, 0.05), 0.20, 1.0)

        if tier == "BARREL":
            power_u = _clamp(self.ratings.power, 0.0, 100.0) / 100.0
            barrel_charge = _clamp(max(charge, 0.85 + 0.15 * power_u), 0.78, 1.0)
            return self._sample_barrel(
                clean,
                realized_x=realized_x,
                realized_z=realized_z,
                charge=barrel_charge,
                approach=mode,
                actual_zone_name=actual_zone_name,
                pitcher_hand=pitcher_hand,
            )
        if tier == "BAD_CONTACT":
            return self._sample_bad_contact(
                clean,
                realized_x=realized_x,
                realized_z=realized_z,
                charge=charge,
                approach=mode,
                actual_zone_name=actual_zone_name,
                pitcher_hand=pitcher_hand,
            )
        return self._sample_whiff(
            clean,
            realized_x=realized_x,
            realized_z=realized_z,
            charge=charge,
            approach=mode,
            actual_zone_name=actual_zone_name,
            pitcher_hand=pitcher_hand,
        )

    def _make_swing(
        self,
        aim_x: float,
        aim_y: float,
        timing_offset_ms: float,
        charge: float,
        approach: str,
        intended_tier: str,
    ) -> SwingInput:
        return SwingInput(
            aim_x=_clamp(aim_x, -3.5, 3.5),
            aim_y=_clamp(aim_y, 1.0, 5.0),
            timing_offset_ms=_clamp(timing_offset_ms, -150.0, 150.0),
            charge=_clamp(charge, 0.0, 1.0),
            approach=approach,
            intended_tier=intended_tier,
        )

    def _sample_barrel(
        self,
        delivery: Dict[str, Any],
        *,
        realized_x: float,
        realized_z: float,
        charge: float,
        approach: str,
        actual_zone_name: str,
        pitcher_hand: str,
    ) -> SwingInput:
        aim_x = realized_x + self.rng.gauss(0.0, 0.03)
        # Span line-drive to fly-ball launch angles (17-34 deg) off the bat cylinder.
        aim_y = realized_z + self.rng.uniform(-0.090, -0.040)
        timing_ms = self.rng.gauss(15.0, 6.0)
        swing = self._make_swing(aim_x, aim_y, timing_ms, charge, approach, "BARREL")

        result = self.bat.resolve_swing(
            delivery, swing, actual_zone_name=actual_zone_name, pitcher_hand=pitcher_hand
        )
        if result.contacted:
            return swing

        # Edge-break fallback: snap cleanly onto the pitch path and verify contact.
        for dy_fb, t_fb in ((-0.01, 15.0), (0.0, 15.0), (0.0, 0.0)):
            snapped = self._make_swing(
                realized_x, realized_z + dy_fb, t_fb, charge, approach, "BARREL"
            )
            if self.bat.resolve_swing(
                delivery, snapped, actual_zone_name=actual_zone_name, pitcher_hand=pitcher_hand
            ).contacted:
                return snapped
        return self._make_swing(realized_x, realized_z, 0.0, charge, approach, "BARREL")

    def _sample_bad_contact(
        self,
        delivery: Dict[str, Any],
        *,
        realized_x: float,
        realized_z: float,
        charge: float,
        approach: str,
        actual_zone_name: str,
        pitcher_hand: str,
    ) -> SwingInput:
        power_u = _clamp(self.ratings.power, 0.0, 100.0) / 100.0
        side_sign = 1.0 if self.bat.spec.batter_side == "R" else -1.0
        mode_roll = self.rng.random()
        is_foul_mode = mode_roll < 0.38
        if is_foul_mode:
            # Late/early follow-through foul-off (abs(spray) > 45 deg -> FOUL).
            dx = 0.0
            dy = self.rng.uniform(0.01, 0.06)
            timing_ms = -52.0
            bad_charge = _clamp(0.15 + 0.25 * power_u, 0.12, 0.50)
        elif mode_roll < 0.66:
            # Topped grounder: committed swing that tops the ball (dy > 0) across infield lanes.
            if self.rng.random() < 0.5:
                dx = -side_sign * self.rng.uniform(0.08, 0.28)
            else:
                dx = side_sign * self.rng.uniform(0.08, 0.32)
            dy = self.rng.uniform(0.025, 0.055)
            timing_ms = self.rng.choice((-10.0, 48.0, 52.0, 56.0, 60.0))
            bad_charge = _clamp(0.58 + 0.30 * power_u, 0.56, 0.89)
        elif mode_roll < 0.80:
            # Handle line-drive contact for singles and outfield hits (below HR launch band).
            dx = side_sign * self.rng.uniform(0.65, 0.78)
            dy = self.rng.uniform(-0.048, -0.034)
            timing_ms = self.rng.choice((-10.0, 48.0, 52.0, 56.0, 60.0))
            bad_charge = _clamp(0.10 + 0.30 * power_u, 0.10, 0.45)
        else:
            # Under-it popup: mix steep catcher/infield pop-ups with shallow bloopers.
            if self.rng.random() < 0.35:
                dx = -side_sign * self.rng.uniform(0.05, 0.25)
                dy = -self.rng.uniform(0.16, 0.20)
                timing_ms = self.rng.choice((-10.0, 5.0, 20.0, 35.0, 48.0))
            else:
                dx = -side_sign * self.rng.uniform(0.42, 0.55)
                dy = -self.rng.uniform(0.11, 0.13)
                timing_ms = self.rng.choice((-10.0, 48.0, 52.0, 56.0, 60.0))
            bad_charge = _clamp(0.10 + 0.28 * power_u, 0.10, 0.40)

        fallback_swing: Optional[SwingInput] = None
        for idx in range(10):
            swing = self._make_swing(
                realized_x + dx,
                realized_z + dy,
                timing_ms,
                bad_charge,
                approach,
                "BAD_CONTACT",
            )
            result = self.bat.resolve_swing(
                delivery, swing, actual_zone_name=actual_zone_name, pitcher_hand=pitcher_hand
            )
            if result.contacted:
                fallback_swing = swing
                if is_foul_mode and abs(result.spray_angle_deg or 0.0) <= 45.0:
                    timing_ms = -58.0 + idx * 3.0
                    continue
                if not is_foul_mode and (
                    result.contact_tier == "BARREL"
                    or (
                        mode_roll < 0.80
                        and result.launch_angle_deg is not None
                        and result.launch_angle_deg >= 16.5
                    )
                    or (
                        mode_roll >= 0.80
                        and result.launch_angle_deg is not None
                        and result.launch_angle_deg < 58.0
                    )
                ):
                    # Nudge vertical aim so bad contact stays out of the HR band.
                    dy += 0.012 if mode_roll < 0.80 else -0.015
                    continue
                return swing
            if is_foul_mode:
                timing_ms = -58.0 + idx * 3.0
            else:
                dx *= 0.75
                dy *= 0.75
                timing_ms = 15.0 + (timing_ms - 15.0) * 0.75

        if fallback_swing is not None:
            return fallback_swing

        for fallback_t in (15.0, 0.0):
            snapped = self._make_swing(
                realized_x, realized_z, fallback_t, bad_charge, approach, "BAD_CONTACT"
            )
            if self.bat.resolve_swing(
                delivery, snapped, actual_zone_name=actual_zone_name, pitcher_hand=pitcher_hand
            ).contacted:
                return snapped
        return self._make_swing(
            realized_x, realized_z, 15.0, bad_charge, approach, "BAD_CONTACT"
        )

    def _sample_whiff(
        self,
        delivery: Dict[str, Any],
        *,
        realized_x: float,
        realized_z: float,
        charge: float,
        approach: str,
        actual_zone_name: str,
        pitcher_hand: str,
    ) -> SwingInput:
        sweet_radius = bat_radius_at(self.bat.spec.sweet_spot_ft, self.bat.spec.sections)
        min_clear = sweet_radius + BALL_RADIUS_FT + self.bat.spec.contact_tolerance_ft

        # Prefer vertical miss direction with more room inside [1.0, 5.0].
        sign_y = -1.0 if realized_z >= 3.0 else 1.0
        dy = sign_y * (min_clear + self.rng.uniform(0.12, 0.35))
        timing_ms = (
            (1.0 if self.rng.random() < 0.5 else -1.0)
            * self.rng.uniform(65.0, 105.0)
            if self.rng.random() < 0.35
            else self.rng.gauss(0.0, 18.0)
        )

        for _ in range(8):
            swing = self._make_swing(
                realized_x, realized_z + dy, timing_ms, charge, approach, "WHIFF"
            )
            result = self.bat.resolve_swing(
                delivery, swing, actual_zone_name=actual_zone_name, pitcher_hand=pitcher_hand
            )
            if not result.contacted:
                return swing
            dy += sign_y * 0.25

        # Extreme fallback outside dwell window.
        return self._make_swing(
            realized_x,
            realized_z + sign_y * 1.2,
            145.0,
            charge,
            approach,
            "WHIFF",
        )
