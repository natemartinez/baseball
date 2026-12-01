"""
Retired statistical ContactResolver module.

Batted-ball contact resolution now runs exclusively through the unified
`Bat` swept-cylinder solver (`backend.engine.batting_engine.bat`) and
`CpuSwingPlanner` (`backend.engine.batting_engine.ai_swing`), followed by
`resolve_contact_outcome` in `contact_outcome.py`.
"""
