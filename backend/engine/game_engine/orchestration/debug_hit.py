"""
Authoritative Pitch-to-Barrel Debug Hit Solver.

Runs the real PitchingEngine -> CpuSwingPlanner (forced contact, weighted
BARREL/BAD_CONTACT) -> Bat.resolve_swing -> resolve_contact_outcome pipeline
on a non-mutating snapshot of the active matchup.
"""

import math
import random
from typing import Any, Dict, Optional

from ...batting_engine.ai_swing import CpuSwingPlanner, sanitize_delivery_for_bat
from ...batting_engine.bat import Bat
from ...batting_engine.batter_info.batters import BatterInstanceManager
from ...batting_engine.contact.contact_outcome import resolve_contact_outcome
from ...game_engine.physics.ball_flight import compute_batted_ball_geometry
from ...pitching_engine import PitchingEngine

_MAX_DEBUG_HIT_ATTEMPTS = 25


def _choose_forced_contact_tier(
    probs: Dict[str, float],
    contact_bias: str,
    rng: random.Random,
) -> str:
    bias = str(contact_bias or 'auto').lower().strip()
    if bias == 'barrel':
        w_barrel, w_bad = 0.85, 0.15
    elif bias == 'bad_contact':
        w_barrel, w_bad = 0.15, 0.85
    else:
        w_barrel = max(0.0, float(probs.get('BARREL', 0.0)))
        w_bad = max(0.0, float(probs.get('BAD_CONTACT', 0.0)))
        total = w_barrel + w_bad
        if total <= 0.0:
            w_barrel, w_bad = 0.25, 0.75
        else:
            w_barrel /= total
            w_bad /= total
    return 'BARREL' if rng.random() < w_barrel else 'BAD_CONTACT'


def simulate_debug_hit(
    engine: Any,
    *,
    contact_bias: str = 'auto',
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Produces a guaranteed fair in-play hit from the active engine matchup
    without mutating live game state (count, outs, score, or fatigue).
    """
    rng = random.Random(seed) if seed is not None else random.Random()
    pitcher = engine.current_pitcher_obj()
    batter = engine.current_batter_obj()
    defense = engine.get_active_defense()

    balls = int(getattr(engine, 'balls', 0) or 0)
    strikes = int(getattr(engine, 'strikes', 0) or 0)
    outs = int(getattr(engine, 'outs', 0) or 0)
    pitch_count = int(getattr(engine, 'pitch_count', 0) or 0)
    recent_pitches = list(getattr(engine, 'recent_pitches', None) or [])

    pitcher_hand = str(
        getattr(pitcher, 'throws', None)
        or getattr(pitcher, 'handedness', None)
        or 'R'
    ).upper()
    if pitcher_hand not in ('L', 'R'):
        pitcher_hand = 'R'

    ratings = BatterInstanceManager.get_adjusted_ratings(
        batter, balls=balls, strikes=strikes, pitcher_hand=pitcher_hand
    )
    bat = Bat.from_ratings(ratings)
    planner = CpuSwingPlanner(ratings, bat, rng=rng)
    pitching_engine = PitchingEngine(pitcher, batter, rng=rng)

    power_u = max(0.0, min(100.0, float(ratings.power))) / 100.0
    last_payload: Optional[Dict[str, Any]] = None

    for _ in range(_MAX_DEBUG_HIT_ATTEMPTS):
        delivery = pitching_engine.execute_pitch(
            balls=balls,
            strikes=strikes,
            outs=outs,
            pitch_count=pitch_count,
            recent_pitches=recent_pitches,
        )
        clean = sanitize_delivery_for_bat(delivery)
        probs = planner.compute_tier_probabilities(clean, balls=balls, strikes=strikes)
        tier = _choose_forced_contact_tier(probs, contact_bias, rng)

        realized_x = float(clean['realized_x'])
        realized_z = float(clean['realized_z'])
        actual_zone_name = str(clean.get('realized_zone_name') or 'heart')
        charge = max(0.20, min(1.0, 0.40 + 0.55 * power_u + rng.gauss(0.0, 0.05)))

        if tier == 'BARREL':
            barrel_charge = max(0.78, min(1.0, max(charge, 0.85 + 0.15 * power_u)))
            swing_input = planner._sample_barrel(
                clean,
                realized_x=realized_x,
                realized_z=realized_z,
                charge=barrel_charge,
                approach='AUTO',
                actual_zone_name=actual_zone_name,
                pitcher_hand=pitcher_hand,
            )
        else:
            swing_input = planner._sample_bad_contact(
                clean,
                realized_x=realized_x,
                realized_z=realized_z,
                charge=charge,
                approach='AUTO',
                actual_zone_name=actual_zone_name,
                pitcher_hand=pitcher_hand,
            )

        bat_res = bat.resolve_swing(
            clean,
            swing_input,
            actual_zone_name=actual_zone_name,
            pitcher_hand=pitcher_hand,
        )
        if not bat_res.contacted:
            continue

        outcome = resolve_contact_outcome(
            bat_res.exit_velocity_mph,
            bat_res.launch_angle_deg,
            bat_res.spray_angle_deg,
            backspin_rpm=bat_res.backspin_rpm,
            sidespin_rpm=bat_res.sidespin_rpm,
            batter_speed=ratings.speed,
            defense=defense,
            rng=rng,
        )
        if outcome is None or outcome.get('batted_ball') is None:
            continue

        payload = {
            'call': outcome['call'],
            'description': outcome['description'],
            'pitch': {
                'pitch_name': clean.get('pitch_name', 'Fastball'),
                'pitch_category': clean.get('pitch_category', 'Fastball'),
                'velocity_mph': round(float(clean.get('velocity_mph', 93.0)), 1),
                'realized_x': round(realized_x, 3),
                'realized_z': round(realized_z, 3),
                'realized_zone_name': actual_zone_name,
                'pitch_effectiveness': round(float(clean.get('pitch_effectiveness', 80.0)), 1),
            },
            'swing': {
                'intended_tier': tier,
                'contact_tier': bat_res.contact_tier,
                'aim_x': round(float(swing_input.aim_x), 3),
                'aim_y': round(float(swing_input.aim_y), 3),
                'timing_offset_ms': round(float(swing_input.timing_offset_ms), 1),
                'charge': round(float(swing_input.charge), 3),
                'exit_velocity_mph': bat_res.exit_velocity_mph,
                'launch_angle_deg': bat_res.launch_angle_deg,
                'spray_angle_deg': bat_res.spray_angle_deg,
            },
            'batted_ball': outcome['batted_ball'],
            'active_defense': defense.to_dict() if hasattr(defense, 'to_dict') else defense,
        }
        last_payload = payload
        if outcome['call'] != 'FOUL':
            return payload

    if last_payload is not None:
        return last_payload
    raise RuntimeError('Unable to generate fair in-play contact within attempt budget')


def solve_targeted_debug_hit(
    engine: Any,
    *,
    target_x_ft: float,
    target_y_ft: float,
    launch_angle_deg: float,
    exit_velocity_mph: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Solves the exit velocity in [45, 122] mph (or uses explicit `exit_velocity_mph`
    when provided) that sends a batted ball at `launch_angle_deg` toward
    `(target_x_ft, target_y_ft)` and runs fielding.
    """
    from ...game_engine.fielding_logic import ActiveDefense

    y_val = max(-40.0, float(target_y_ft))
    x_val = float(target_x_ft)
    launch = max(-25.0, min(88.5, float(launch_angle_deg)))
    if abs(x_val) < 1e-6 and abs(y_val) < 1e-6:
        y_val = 1.0
    spray = max(-180.0, min(180.0, math.degrees(math.atan2(x_val, y_val))))
    target_dist = max(1.0, math.hypot(x_val, y_val))

    if exit_velocity_mph is not None:
        min_ev = 20.0 if launch >= 70.0 else 45.0
        solved_ev = max(min_ev, min(110.0, float(exit_velocity_mph)))
    else:
        lo_ev, hi_ev = 45.0, 122.0
        g_lo = compute_batted_ball_geometry(lo_ev, launch, spray, wall_enabled=False)
        g_hi = compute_batted_ball_geometry(hi_ev, launch, spray, wall_enabled=False)
        d_lo = float(g_lo['distance_ft']) if g_lo else 0.0
        d_hi = float(g_hi['distance_ft']) if g_hi else 500.0

        if target_dist < d_lo and launch >= 45.0:
            # Steep pop-up targeting inside minimum 45 mph distance (e.g. Catcher zone):
            # steepen launch angle toward 88.5 deg first, then lower EV down to 20 mph if needed.
            lo_la, hi_la = launch, 88.5
            g_steep = compute_batted_ball_geometry(lo_ev, hi_la, spray, wall_enabled=False)
            d_steep = float(g_steep['distance_ft']) if g_steep else 0.0
            if target_dist >= d_steep:
                for _ in range(18):
                    mid_la = 0.5 * (lo_la + hi_la)
                    g_mid = compute_batted_ball_geometry(lo_ev, mid_la, spray, wall_enabled=False)
                    d_mid = float(g_mid['distance_ft']) if g_mid else 0.0
                    if d_mid > target_dist:
                        lo_la = mid_la
                    else:
                        hi_la = mid_la
                launch = 0.5 * (lo_la + hi_la)
                solved_ev = lo_ev
            else:
                launch = 88.5
                ev_low, ev_high = 20.0, lo_ev
                for _ in range(18):
                    mid_ev = 0.5 * (ev_low + ev_high)
                    g_mid = compute_batted_ball_geometry(mid_ev, launch, spray, wall_enabled=False)
                    d_mid = float(g_mid['distance_ft']) if g_mid else 0.0
                    if d_mid < target_dist:
                        ev_low = mid_ev
                    else:
                        ev_high = mid_ev
                solved_ev = 0.5 * (ev_low + ev_high)
        elif target_dist <= d_lo:
            solved_ev = lo_ev
        elif target_dist >= d_hi:
            solved_ev = hi_ev
        else:
            for _ in range(18):
                mid = 0.5 * (lo_ev + hi_ev)
                g_mid = compute_batted_ball_geometry(mid, launch, spray, wall_enabled=False)
                d_mid = float(g_mid['distance_ft']) if g_mid else 0.0
                if d_mid < target_dist:
                    lo_ev = mid
                else:
                    hi_ev = mid
            solved_ev = 0.5 * (lo_ev + hi_ev)

    defense = engine.get_active_defense() if engine is not None else ActiveDefense.default()
    outcome = resolve_contact_outcome(
        round(solved_ev, 1),
        round(launch, 1),
        round(spray, 1),
        defense=defense,
    )
    if outcome is None or outcome.get('batted_ball') is None:
        raise RuntimeError('Unable to solve targeted batted ball trace')

    return {
        'call': outcome['call'],
        'description': outcome['description'],
        'pitch': None,
        'swing': {
            'intended_tier': 'TARGET',
            'contact_tier': 'TARGET',
            'exit_velocity_mph': round(solved_ev, 1),
            'launch_angle_deg': round(launch, 1),
            'spray_angle_deg': round(spray, 1),
        },
        'batted_ball': outcome['batted_ball'],
        'target': {
            'x_ft': round(x_val, 1),
            'y_ft': round(y_val, 1),
            'distance_ft': round(target_dist, 1),
        },
        'active_defense': defense.to_dict() if hasattr(defense, 'to_dict') else defense,
    }
