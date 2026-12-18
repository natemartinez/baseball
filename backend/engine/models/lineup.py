"""
Starting lineup selection and batting-order assignment for 1-9 lineups.

Keeps the full roster available while ensuring the active batting order is a
nine-player unit that cycles 1 through 9, covering standard defensive
positions with sensible fallbacks.
"""

from typing import Any, Dict, List

STARTER_POSITIONS = ('C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH')

POSITION_ALIASES: Dict[str, tuple] = {
    'OF': ('LF', 'CF', 'RF'),
    'IF': ('2B', 'SS', '3B'),
    'UTIL': STARTER_POSITIONS,
    '': STARTER_POSITIONS,
}

FLEX_ALTERNATES: Dict[str, tuple] = {
    'C': ('DH', '1B'),
    '1B': ('DH', '3B'),
    '2B': ('SS', '3B', 'DH'),
    '3B': ('1B', 'SS', 'DH'),
    'SS': ('2B', '3B', 'DH'),
    'LF': ('CF', 'RF', 'DH'),
    'CF': ('LF', 'RF', 'DH'),
    'RF': ('LF', 'CF', 'DH'),
    'DH': ('1B', 'LF', 'RF'),
}


def _position(player: Any) -> str:
    pos = str(getattr(player, 'position', '') or '').upper().strip()
    return pos


def _eligible_positions(player: Any) -> tuple:
    pos = _position(player)
    if pos in STARTER_POSITIONS:
        return (pos,)
    return POSITION_ALIASES.get(pos, STARTER_POSITIONS)


def _batting_order(player: Any) -> int:
    raw = getattr(player, 'batting_order', None)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 999
    return value if value > 0 else 999


def _rating_sum(player: Any) -> float:
    total = 0.0
    for key in ('Contact', 'Power', 'Fielding'):
        getter = getattr(player, 'get_rating', None)
        if callable(getter):
            try:
                total += float(getter(key, 0.0) or 0.0)
                continue
            except (TypeError, ValueError):
                pass
        ratings = getattr(player, 'ratings', None)
        if isinstance(ratings, dict):
            total += float(ratings.get(key.lower(), 0.0) or 0.0)
    return total


def _starter_score(player: Any) -> float:
    order = _batting_order(player)
    explicit_bonus = 1_000_000.0 - order * 1000.0 if order < 999 else 0.0
    stats = getattr(player, 'season_stats', None) or {}
    try:
        pa = float(stats.get('plateAppearances') or 0.0)
    except (TypeError, ValueError):
        pa = 0.0
    try:
        games = float(stats.get('gamesPlayed') or 0.0)
    except (TypeError, ValueError):
        games = 0.0
    return explicit_bonus + pa + games * 3.0 + _rating_sum(player) * 0.5


def select_starting_lineup(players: List[Any], max_size: int = 9) -> List[Any]:
    """Selects and orders up to ``max_size`` starters, assigning batting_order 1..N."""
    candidates = [p for p in players if p is not None]
    if not candidates:
        return []

    selected: List[Any] = []
    used_ids = set()
    assigned_positions: Dict[str, Any] = {}

    def take(player: Any, position: str) -> None:
        selected.append(player)
        used_ids.add(id(player))
        assigned_positions[position] = player
        try:
            player.position = position
        except Exception:
            pass

    # 1. Preserve explicit batting orders from seed/DB data where possible.
    explicit = sorted(
        [p for p in candidates if _batting_order(p) < 999],
        key=_batting_order,
    )
    for player in explicit:
        if len(selected) >= max_size:
            break
        if id(player) in used_ids:
            continue
        eligible = _eligible_positions(player)
        primary = eligible[0]
        try_positions = [primary, *FLEX_ALTERNATES.get(primary, ()), *eligible]
        for position in try_positions:
            if position not in assigned_positions:
                take(player, position)
                break

    # 2. Fill open positions with the best available exact-position player.
    for position in STARTER_POSITIONS:
        if len(selected) >= max_size:
            break
        if position in assigned_positions:
            continue
        remaining = [p for p in candidates if id(p) not in used_ids]
        if not remaining:
            break
        if position == 'DH':
            pool = remaining
        else:
            exact = [p for p in remaining if position in _eligible_positions(p)]
            pool = exact or remaining
        best = max(pool, key=_starter_score)
        take(best, position)

    # 3. Top up if the roster is smaller or positions were sparse.
    if len(selected) < max_size:
        remaining = sorted(
            [p for p in candidates if id(p) not in used_ids],
            key=_starter_score,
            reverse=True,
        )
        for player in remaining:
            if len(selected) >= max_size:
                break
            take(player, 'DH')

    lineup = selected[:max_size]
    for index, player in enumerate(lineup, start=1):
        try:
            player.batting_order = index
        except Exception:
            pass
    return lineup


def order_roster_lineup(players: List[Any], max_size: int = 9) -> List[Any]:
    """Returns starters (batting_order 1..9) followed by bench players (10+)."""
    candidates = [p for p in players if p is not None]
    starters = select_starting_lineup(candidates, max_size=max_size)
    starter_ids = {id(p) for p in starters}
    bench = sorted(
        [p for p in candidates if id(p) not in starter_ids],
        key=_starter_score,
        reverse=True,
    )
    for index, player in enumerate(bench, start=len(starters) + 1):
        try:
            player.batting_order = index
        except Exception:
            pass
    return starters + bench
