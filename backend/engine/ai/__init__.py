"""
AI Decision-Making Package.

Namespace root for pure CPU decision modules (`batting`, and future `pitching`,
`baserunning`, and `fielding`). Kept intentionally free of eager submodule
imports so `game_engine` and physics engines never hit circular imports when
importing a single AI domain.
"""
