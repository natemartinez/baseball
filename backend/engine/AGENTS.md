# Backend Engine Architecture Guidelines

## Cold Path vs. Hot Path Separation
- **Cold Path (Game Load / Mound Entry / Substitution):** Precompute and cache static per-player and per-lineup data once—normalized hot zones, pitch arsenals, baseline pitch metrics, defensive starting alignments, and translated kinematic parameters (sprint speed, reaction delay, glove/vertical reach, arm traits).
- **Hot Path (Per-Pitch Loop):** Do not re-parse raw `Player` dictionaries or re-instantiate default fielders/ratings on every pitch. Read cached Cold Path baselines and evaluate only live dynamic state (count, fatigue/pitch count, confidence/effectiveness deltas, runners/outs, and trajectory/intercept physics).

## Unified Physics & Stage 1/2 Contract Guardrails
- **Single Physics Authority:** Keep bat-ball contact physics in `backend/engine/batting_engine/bat.py` (`Bat.resolve_swing`); never duplicate collision/restitution solvers on the frontend. Keep `build_pitch_path` aligned with `frontend/app/src/components/gamefield/pitchPath.ts` (`release_point_ft`, LHP horizontal break sign, and `clamp_time=False` for post-plate continuation).
- **Stage 1 / Stage 2 Parity:** When AI plans are pre-computed in Stage 1 (`start_pitch`), Stage 2 (`resolve_pitch`) must default `batter_approach=None` to preserve `pending.effective_approach` (only re-rolling on an explicit override) and include `'handedness'` in `pending.pitcher_ratings`.
- **Nullable Numeric Fields & Standalone Imports:** Use explicit `is None` checks (never `or`, since `0.0` is valid) for coordinates/effectiveness fields, and verify standalone module imports (`python -c "from backend.engine.batting_engine.bat import Bat"`) because `tests/conftest.py` imports `GameEngine` first and can mask import cycles.
- **3D Swing Lifecycle vs. Input Gating:** In `BattingLayer.tsx` (`useFrame`), keep active swing progression (`swingingRef.current`) independent of `inputEnabled` so `RESOLVING`/`REACTING` or modal transitions never snap an active swing back to idle; clear `pressingRef` whenever `pitchPhase !== 'IN_FLIGHT'`.
