"""
Immutable baserunner snapshot model.

A ``Baserunner`` is a read-only, role-specific snapshot copied from the
originating ``Player`` when that player becomes a runner. It never holds a
reference back to the live lineup Player, so later lineup swaps or Player
mutations cannot change a runner already on base.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple


DEFAULT_RUNNER_SPEED = 65.0
DEFAULT_JERSEY_NUMBER = 99


def _clamp_speed(value: Any, default: float = DEFAULT_RUNNER_SPEED) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return float(default)
    return max(0.0, min(100.0, numeric))


def _coerce_jersey_number(*values: Any, default: int = DEFAULT_JERSEY_NUMBER) -> int:
    for value in values:
        if value is None:
            continue
        if isinstance(value, bool):
            continue
        try:
            if isinstance(value, (int, float)):
                return int(value)
            text = str(value).strip().lstrip('#')
            if text.isdigit():
                return int(text)
        except (TypeError, ValueError):
            continue
    return int(default)


def _freeze_number_map(raw: Any) -> Mapping[str, float]:
    if not isinstance(raw, Mapping):
        return MappingProxyType({})
    frozen: Dict[str, float] = {}
    for key, value in raw.items():
        try:
            frozen[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return MappingProxyType(frozen)


def _trait_names(raw: Any) -> Tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        return (raw,)
    if not isinstance(raw, Iterable):
        return ()
    names = []
    for trait in raw:
        if isinstance(trait, str):
            names.append(trait)
        elif isinstance(trait, Mapping):
            name = trait.get('name') or trait.get('trait') or trait.get('id')
            if name is not None:
                names.append(str(name))
    return tuple(names)


def _lookup_rating(mapping: Any, keys: Tuple[str, ...]) -> Optional[Any]:
    if not isinstance(mapping, Mapping):
        return None
    for wanted in keys:
        if wanted in mapping:
            return mapping[wanted]
    lowered = {str(k).lower().strip().replace(' ', '_'): v for k, v in mapping.items()}
    for wanted in keys:
        normalized = wanted.lower().strip().replace(' ', '_')
        if normalized in lowered:
            return lowered[normalized]
        if f'{normalized}_rating' in lowered:
            return lowered[f'{normalized}_rating']
    return None


@dataclass(frozen=True, eq=False)
class Baserunner:
    """Frozen player snapshot used while a runner occupies a base."""

    id: Any = None
    name: str = 'Batter'
    jersey_number: int = DEFAULT_JERSEY_NUMBER
    position: str = 'DH'
    team: Optional[str] = None
    bats: str = 'R'
    handedness: str = 'R'
    speed: float = DEFAULT_RUNNER_SPEED
    ratings: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    zones: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    traits: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # Normalize values even when a caller constructed Baserunner directly.
        object.__setattr__(self, 'name', str(self.name or 'Batter'))
        object.__setattr__(self, 'jersey_number', _coerce_jersey_number(self.jersey_number))
        object.__setattr__(self, 'position', str(self.position or 'DH'))
        object.__setattr__(self, 'bats', str(self.bats or self.handedness or 'R'))
        object.__setattr__(self, 'handedness', str(self.handedness or self.bats or 'R'))
        object.__setattr__(self, 'speed', _clamp_speed(self.speed))
        if not isinstance(self.ratings, MappingProxyType):
            object.__setattr__(self, 'ratings', _freeze_number_map(self.ratings))
        if not isinstance(self.zones, MappingProxyType):
            object.__setattr__(self, 'zones', _freeze_number_map(self.zones))
        if not isinstance(self.traits, tuple):
            object.__setattr__(self, 'traits', _trait_names(self.traits))

    @classmethod
    def from_player(
        cls,
        player: Any,
        *,
        team: Optional[str] = None,
        speed: Optional[float] = None,
    ) -> 'Baserunner':
        """Creates a frozen runner snapshot copied from a Player-like object."""
        if player is None:
            return cls(
                id=1,
                name='Batter',
                jersey_number=DEFAULT_JERSEY_NUMBER,
                position='DH',
                team=team,
                bats='R',
                handedness='R',
                speed=_clamp_speed(speed if speed is not None else DEFAULT_RUNNER_SPEED),
            )

        if isinstance(player, Baserunner):
            return player
        if isinstance(player, Mapping):
            snapshot = cls.from_dict(player)
            if team is not None or speed is not None:
                return cls(
                    id=snapshot.id,
                    name=snapshot.name,
                    jersey_number=snapshot.jersey_number,
                    position=snapshot.position,
                    team=team if team is not None else snapshot.team,
                    bats=snapshot.bats,
                    handedness=snapshot.handedness,
                    speed=_clamp_speed(speed if speed is not None else snapshot.speed),
                    ratings=dict(snapshot.ratings),
                    zones=dict(snapshot.zones),
                    traits=snapshot.traits,
                )
            return snapshot

        player_id = getattr(player, 'id', None)
        name = getattr(player, 'name', None) or 'Batter'
        jersey = _coerce_jersey_number(
            getattr(player, 'jersey_number', None),
            getattr(player, 'number', None),
        )
        position = getattr(player, 'position', None) or 'DH'
        vitals = getattr(player, 'vitals', None)
        if not isinstance(vitals, Mapping):
            vitals = {}

        handedness = getattr(player, 'handedness', None) or vitals.get('handedness')
        bats = (
            getattr(player, 'bats', None)
            or vitals.get('bats')
            or handedness
            or 'R'
        )
        handedness = handedness or bats

        ratings_raw = getattr(player, 'ratings', None)
        if not isinstance(ratings_raw, Mapping):
            ratings_raw = {}
        zones_raw = getattr(player, 'zones', None)
        if not isinstance(zones_raw, Mapping):
            zones_raw = getattr(player, 'hot_zones', None)
        if not isinstance(zones_raw, Mapping):
            zones_raw = {}

        if speed is None:
            speed_candidate = getattr(player, 'speed', None)
            if speed_candidate is None:
                speed_candidate = _lookup_rating(ratings_raw, ('speed', 'speed_rating'))
            if speed_candidate is None:
                speed_candidate = DEFAULT_RUNNER_SPEED
            speed_value = _clamp_speed(speed_candidate)
        else:
            speed_value = _clamp_speed(speed)

        resolved_team = team if team is not None else (
            getattr(player, 'team', None)
            or vitals.get('team')
        )

        return cls(
            id=player_id,
            name=str(name),
            jersey_number=jersey,
            position=str(position),
            team=resolved_team,
            bats=str(bats or 'R'),
            handedness=str(handedness or 'R'),
            speed=speed_value,
            ratings=_freeze_number_map(ratings_raw),
            zones=_freeze_number_map(zones_raw),
            traits=_trait_names(getattr(player, 'traits', None)),
        )

    @classmethod
    def from_dict(cls, raw: Any) -> 'Baserunner':
        """Hydrates a runner snapshot from a legacy dict or serialized payload."""
        if isinstance(raw, Baserunner):
            return raw
        if not isinstance(raw, Mapping):
            return cls()
        handedness = str(raw.get('handedness') or raw.get('bats') or 'R')
        bats = str(raw.get('bats') or raw.get('handedness') or 'R')
        ratings_raw = raw.get('ratings') if isinstance(raw.get('ratings'), Mapping) else {}
        zones_raw = raw.get('zones') if isinstance(raw.get('zones'), Mapping) else {}
        if not zones_raw and isinstance(raw.get('hot_zones'), Mapping):
            zones_raw = raw.get('hot_zones')
        raw_speed = raw.get('speed')
        if raw_speed is None:
            raw_speed = raw.get('speed_rating', DEFAULT_RUNNER_SPEED)
        return cls(
            id=raw.get('id'),
            name=str(raw.get('name') or 'Batter'),
            jersey_number=_coerce_jersey_number(
                raw.get('jersey_number'), raw.get('number')
            ),
            position=str(raw.get('position') or 'DH'),
            team=raw.get('team'),
            bats=bats,
            handedness=handedness,
            speed=_clamp_speed(raw_speed),
            ratings=_freeze_number_map(ratings_raw),
            zones=_freeze_number_map(zones_raw),
            traits=_trait_names(raw.get('traits')),
        )

    @property
    def model_key(self) -> str:
        """Stable discriminator for future specialized runner models."""
        return 'generic'

    def to_dict(self) -> Dict[str, Any]:
        """Returns the stable runner JSON shape used by the game state payload."""
        return {
            'id': self.id,
            'name': self.name,
            'jersey_number': self.jersey_number,
            'position': self.position,
            'team': self.team,
            'speed': float(self.speed),
        }

    # Read-only mapping compatibility for legacy consumers and serializers.
    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key == 'speed_rating' and key not in data:
            return self.speed
        if key not in data:
            raise KeyError(key)
        return data[key]

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        return key in self.to_dict() or (key == 'speed_rating')

    def keys(self):
        return self.to_dict().keys()

    def items(self):
        return self.to_dict().items()

    def __iter__(self):
        return iter(self.to_dict())

    def __len__(self) -> int:
        return len(self.to_dict())

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Baserunner):
            return self.to_dict() == other.to_dict()
        if isinstance(other, Mapping):
            own = self.to_dict()
            if not other:
                return False
            for key, value in other.items():
                if key not in own:
                    return False
                if own[key] != value:
                    return False
            return True
        return NotImplemented

    def __repr__(self) -> str:
        return (
            f"Baserunner(id={self.id!r}, name={self.name!r}, "
            f"base_speed={self.speed:.1f}, team={self.team!r})"
        )


def coerce_runner(value: Any) -> Optional[Baserunner]:
    """Normalizes legacy dicts/Players into a Baserunner at API boundaries."""
    if value is None:
        return None
    if isinstance(value, Baserunner):
        return value
    if isinstance(value, Mapping):
        return Baserunner.from_dict(value)
    # Player-like objects (including Player instances).
    if hasattr(value, 'name') or hasattr(value, 'ratings'):
        try:
            return Baserunner.from_player(value)
        except Exception:
            return None
    return None


def coerce_bases(bases: Any) -> Dict[str, Optional[Baserunner]]:
    """Normalizes a bases mapping without mutating the input."""
    normalized: Dict[str, Optional[Baserunner]] = {
        'first': None,
        'second': None,
        'third': None,
    }
    if not isinstance(bases, Mapping):
        return normalized
    for base in ('first', 'second', 'third'):
        normalized[base] = coerce_runner(bases.get(base))
    return normalized
