# Backend Engine Architecture Guidelines

## Cold Path vs. Hot Path Separation
- **Cold Path (Game Load / Mound Entry / Substitution):** Precompute and cache static per-player and per-lineup data once—normalized hot zones, pitch arsenals, baseline pitch metrics, defensive starting alignments, and translated kinematic parameters (sprint speed, reaction delay, glove/vertical reach, arm traits).
- **Hot Path (Per-Pitch Loop):** Do not re-parse raw `Player` dictionaries or re-instantiate default fielders/ratings on every pitch. Read cached Cold Path baselines and evaluate only live dynamic state (count, fatigue/pitch count, confidence/effectiveness deltas, runners/outs, and trajectory/intercept physics).
