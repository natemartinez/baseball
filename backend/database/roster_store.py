"""
In-Memory Roster Store.

Provides thread-safe, pre-warmed caching of teams, rosters, and Player domain objects.
Eliminates database queries and deserialization overhead during active game execution,
delivering O(1) constant-time access for runtime operations.
"""

import copy
from dataclasses import replace
import threading
from typing import Any, Dict, List, Optional, Tuple

from backend.database.db import (
    LEGACY_PLAYER_ID_MAP,
    get_all_teams as db_get_all_teams,
    get_team_roster_players as db_get_team_roster_players,
)
from backend.engine.models.lineup import order_roster_lineup
from backend.engine.models.player import Player
from backend.engine.models.team_strategy import (
    NEUTRAL_TEAM_STRATEGY,
    TeamStrategyProfile,
    load_team_strategies,
)


class RosterStore:
    """Thread-safe in-memory cache for teams, rosters, and players."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._teams: List[Dict[str, Any]] = []
        self._teams_by_id: Dict[int, Dict[str, Any]] = {}
        self._teams_by_name: Dict[str, Dict[str, Any]] = {}
        self._rosters: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self._players_by_id: Dict[Tuple[int, int], Player] = {}
        self._team_strategies_by_id: Dict[int, TeamStrategyProfile] = {}
        self._team_strategies_by_name: Dict[str, TeamStrategyProfile] = {}
        self._is_warmed: bool = False

    @property
    def is_warmed(self) -> bool:
        with self._lock:
            return self._is_warmed

    def clear(self) -> None:
        """Clears all cached in-memory structures."""
        with self._lock:
            self._teams.clear()
            self._teams_by_id.clear()
            self._teams_by_name.clear()
            self._rosters.clear()
            self._players_by_id.clear()
            self._team_strategies_by_id.clear()
            self._team_strategies_by_name.clear()
            self._is_warmed = False

    def warmup(self, season: int = 2026, force: bool = False) -> None:
        """
        Eagerly loads all teams and rosters into memory from SQLite.
        The seeded database is the single authoritative source for 2026 rosters.
        Guarantees that subsequent queries execute in O(1) with zero SQL.
        """
        with self._lock:
            if self._is_warmed and not force:
                return

            raw_teams = db_get_all_teams()
            self._teams = [dict(t) for t in raw_teams]
            self._team_strategies_by_id.clear()
            self._team_strategies_by_name.clear()
            loaded_strategies = load_team_strategies()
            for key, profile in loaded_strategies.items():
                self._team_strategies_by_name[key.strip().lower()] = profile

            for t in self._teams:
                t_id = t["id"]
                t_name = t["name"]
                t_abbr = t.get("abbreviation") or ("NYY" if "yankees" in t_name.lower() else "NYM")

                self._teams_by_id[t_id] = t
                self._teams_by_name[t_name.lower()] = t
                if t_abbr:
                    self._teams_by_name[t_abbr.lower()] = t

                strategy = (
                    loaded_strategies.get(t_abbr.upper())
                    or loaded_strategies.get(t_name.lower())
                    or NEUTRAL_TEAM_STRATEGY
                )
                if strategy is not NEUTRAL_TEAM_STRATEGY and strategy.team_id is None:
                    strategy = replace(strategy, team_id=t_id)
                self._team_strategies_by_id[t_id] = strategy
                self._team_strategies_by_name[t_name.lower()] = strategy
                if t_abbr:
                    self._team_strategies_by_name[t_abbr.lower()] = strategy

                db_players = list(db_get_team_roster_players(t_name, season=season))
                all_team_players = list(db_players)

                pos_players = [p for p in all_team_players if not p.is_pitcher]
                pitchers = [p for p in all_team_players if p.is_pitcher]

                seen_pitcher_ids = set()
                unique_pitchers = []
                for p in pitchers:
                    if p.id not in seen_pitcher_ids:
                        seen_pitcher_ids.add(p.id)
                        unique_pitchers.append(p)

                # Seeded 2026 rosters mark the top five starters explicitly
                # (position=SP, role=starter). Fill any gap deterministically
                # only when a smaller/custom roster lacks five explicit starters.
                explicit_starters = [
                    p for p in unique_pitchers
                    if getattr(p, "role", None) == "starter" or getattr(p, "position", None) == "SP"
                ]
                starters = list(explicit_starters[:5])
                starter_ids = {p.id for p in starters}
                for p in unique_pitchers:
                    if len(starters) >= 5:
                        break
                    if p.id not in starter_ids:
                        starters.append(p)
                        starter_ids.add(p.id)
                bullpen = [p for p in unique_pitchers if p.id not in starter_ids]

                # Position players: select a nine-man starting lineup (1-9)
                # and keep the remaining players as bench depth (10+).
                position_players = order_roster_lineup(pos_players)

                self._rosters[(t_id, season)] = {
                    "team_id": t_id,
                    "team_name": t_name,
                    "all_players": list(all_team_players),
                    "position_players": position_players,
                    "pitchers": {
                        "starters": starters,
                        "bullpen": bullpen,
                    },
                }

                for p in all_team_players:
                    if p.id is not None:
                        self._players_by_id[(int(p.id), season)] = p

            self._is_warmed = True

    def get_all_teams(self) -> List[Dict[str, Any]]:
        """Returns all registered teams in O(1) time."""
        if not self._is_warmed:
            self.warmup()
        with self._lock:
            return [dict(t) for t in self._teams]

    def get_team(self, identifier: Any) -> Optional[Dict[str, Any]]:
        """Resolves team by integer ID, string ID, exact name, or abbreviation in O(1) time."""
        if identifier is None:
            return None
        if not self._is_warmed:
            self.warmup()

        with self._lock:
            # Check by integer ID
            if isinstance(identifier, int) or str(identifier).isdigit():
                t = self._teams_by_id.get(int(identifier))
                if t:
                    return dict(t)

            # Check by name or abbreviation (case-insensitive)
            key = str(identifier).strip().lower()
            t = self._teams_by_name.get(key)
            if t:
                return dict(t)

            return None

    def get_team_strategy(self, identifier: Any) -> TeamStrategyProfile:
        """Resolves team strategy profile by ID, name, or abbreviation in O(1) time."""
        if identifier is None:
            return NEUTRAL_TEAM_STRATEGY
        if not self._is_warmed:
            self.warmup()

        with self._lock:
            is_int = isinstance(identifier, int) and not isinstance(identifier, bool)
            if is_int or str(identifier).strip().isdigit():
                strategy = self._team_strategies_by_id.get(int(identifier))
                if strategy is not None:
                    return strategy

            key = str(identifier).strip().lower()
            if not key:
                return NEUTRAL_TEAM_STRATEGY
            return self._team_strategies_by_name.get(key, NEUTRAL_TEAM_STRATEGY)

    def get_roster(
        self, team_identifier: Any, season: int = 2026, clone: bool = True
    ) -> Optional[Dict[str, Any]]:
        """
        Retrieves categorized roster for a team in O(1) time.
        When clone=True, returns deep copies of Player instances to isolate in-game mutations.
        """
        if not self._is_warmed:
            self.warmup(season=season)

        team = self.get_team(team_identifier)
        if not team:
            return None

        team_id = team["id"]
        with self._lock:
            cached = self._rosters.get((team_id, season))
            if not cached:
                return None

            if clone:
                return {
                    "team_id": cached["team_id"],
                    "team_name": cached["team_name"],
                    "all_players": [copy.deepcopy(p) for p in cached.get("all_players", [])],
                    "position_players": [copy.deepcopy(p) for p in cached["position_players"]],
                    "pitchers": {
                        "starters": [copy.deepcopy(p) for p in cached["pitchers"]["starters"]],
                        "bullpen": [copy.deepcopy(p) for p in cached["pitchers"]["bullpen"]],
                    },
                }

            return {
                "team_id": cached["team_id"],
                "team_name": cached["team_name"],
                "all_players": list(cached.get("all_players", [])),
                "position_players": list(cached["position_players"]),
                "pitchers": {
                    "starters": list(cached["pitchers"]["starters"]),
                    "bullpen": list(cached["pitchers"]["bullpen"]),
                },
            }

    def get_player(
        self, player_id: Any, season: int = 2026, clone: bool = False
    ) -> Optional[Player]:
        """Resolves player by authoritative primary key ID or legacy alias in O(1) time."""
        if player_id is None:
            return None
        if not self._is_warmed:
            self.warmup(season=season)

        try:
            pid = int(player_id)
        except (ValueError, TypeError):
            return None

        with self._lock:
            p = self._players_by_id.get((pid, season))
            if not p and pid in LEGACY_PLAYER_ID_MAP:
                mapped_id = LEGACY_PLAYER_ID_MAP[pid]
                p = self._players_by_id.get((mapped_id, season))

            if p and clone:
                return copy.deepcopy(p)
            return p


# Global singleton instance
roster_store = RosterStore()
