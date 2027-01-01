"""
MLB Database Seeder.
Initializes SQLite schema and populates test rosters for the New York Yankees
and New York Mets with complete Statcast ratings, pitch arsenals, and trait profiles.
"""

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import sys

# Ensure repository root is on sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.db import (
    DB_PATH,
    add_player,
    get_metadata,
    init_db,
    set_metadata,
)

LEAGUE_AVG_SLG = 0.400

SEED_DATA_PATH = ROOT_DIR / 'backend' / 'database' / 'seed_data_2026.json'
CURATED_SEED_DATA_PATH = ROOT_DIR / 'backend' / 'database' / 'seed_data.json'
STATCAST_PROFILES_PATH = ROOT_DIR / 'backend' / 'database' / 'statcast_profiles.json'


def _seed_document(seed_path=None) -> dict:
    path = Path(seed_path) if seed_path is not None else Path(SEED_DATA_PATH)
    if not path.exists():
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f'Warning: Failed to load from {path}: {e}')
        return {}


def active_seed_identity(seed_path=None) -> dict:
    """Returns version + checksum identity for the active seed seed file."""
    path = Path(seed_path) if seed_path is not None else Path(SEED_DATA_PATH)
    if not path.exists():
        return {'version': None, 'checksum': None, 'path': str(path)}
    raw = path.read_bytes()
    data = {}
    try:
        data = json.loads(raw.decode('utf-8'))
    except Exception:
        data = {}
    return {
        'version': str(data.get('version') or ''),
        'checksum': hashlib.sha256(raw).hexdigest(),
        'path': str(path),
    }


def is_seed_current(season: int = 2026) -> bool:
    """True when SQLite metadata matches the active seed file identity."""
    identity = active_seed_identity()
    if not identity.get('checksum'):
        return False
    stored_version = get_metadata('seed_version')
    stored_checksum = get_metadata('seed_checksum')
    stored_season = get_metadata('seed_season')
    return (
        stored_version == identity.get('version')
        and stored_checksum == identity.get('checksum')
        and stored_season == str(season)
    )


def _record_seed_metadata(season: int, profiles_applied: bool = False) -> None:
    identity = active_seed_identity()
    set_metadata('seed_version', identity.get('version') or '')
    set_metadata('seed_checksum', identity.get('checksum') or '')
    set_metadata('seed_season', str(season))
    set_metadata('seed_path', identity.get('path') or '')
    set_metadata('seed_profiles_applied', '1' if profiles_applied else '0')


def _normalize_player_name(name) -> str:
    return ' '.join(str(name or '').strip().lower().split())


def load_profiles(profiles_path=None) -> list:
    """Loads generated Statcast profile records from a profiles artifact."""
    path = Path(profiles_path) if profiles_path else STATCAST_PROFILES_PATH
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return list(data.get('players', []))
    return []


def merge_players_seed(
    base_players: list,
    profile_players: list,
    *,
    zones_only: bool = False,
) -> list:
    """
    Merges generated Statcast profiles into base seed player records.

    Matching is by MLBAM id (if present on both sides) or normalized name.
    Base identity fields (id, team, jersey, position/role, handedness) are
    preserved for existing seed players; performance fields from statcast
    profiles override them, while fallback profiles only fill missing fields.
    When ``zones_only=True``, only ``zone_xwoba`` is overlaid onto matching
    curated players so ratings, arsenals, motion_bio, and vitals stay intact.
    """
    merged = [copy.deepcopy(p) for p in (base_players or [])]
    by_name = {}
    by_mlb_id = {}
    for idx, player in enumerate(merged):
        by_name[_normalize_player_name(player.get('name'))] = idx
        for key in ('mlb_id', 'id'):
            if player.get(key) is not None:
                by_mlb_id[player.get(key)] = idx

    for raw_profile in profile_players or []:
        if not isinstance(raw_profile, dict):
            continue
        profile = copy.deepcopy(raw_profile)
        match_idx = None
        if profile.get('mlb_id') is not None:
            match_idx = by_mlb_id.get(profile.get('mlb_id'))
        if match_idx is None:
            match_idx = by_name.get(_normalize_player_name(profile.get('name')))

        identity_keys = ('name', 'team', 'position', 'role', 'jersey_number', 'throws', 'bats')
        is_fallback = str(profile.get('source') or '').lower() == 'fallback'

        if match_idx is not None:
            base = merged[match_idx]
            if zones_only:
                if not is_fallback:
                    zone_xwoba = profile.get('zone_xwoba')
                    if isinstance(zone_xwoba, (list, dict)) and zone_xwoba:
                        base['zone_xwoba'] = zone_xwoba
                if profile.get('mlb_id') is not None and base.get('mlb_id') is None:
                    base['mlb_id'] = profile.get('mlb_id')
                continue
            if is_fallback:
                # Fallback profiles never overwrite curated data; only fill gaps.
                for key, value in profile.items():
                    if key in ('id', 'profile_source', 'profile_confidence', 'mlb_id'):
                        continue
                    if base.get(key) in (None, '', [], {}):
                        base[key] = value
            else:
                for key, value in profile.items():
                    if key in ('id', 'profile_source', 'profile_confidence', 'mlb_id') or key in identity_keys:
                        continue
                    if key in ('ratings', 'season_stats'):
                        base_val = base.get(key)
                        if not isinstance(base_val, dict):
                            base_val = {}
                        merged_map = dict(base_val)
                        if isinstance(value, dict):
                            merged_map.update(value)
                        base[key] = merged_map
                    elif key == 'vitals':
                        if not base.get('vitals') and isinstance(value, dict):
                            base['vitals'] = dict(value)
                    elif key == 'arsenal' and isinstance(value, list) and value:
                        base[key] = value
                    elif key == 'zone_xwoba' and isinstance(value, (list, dict)) and value:
                        base[key] = value
                    elif key == 'hot_zones' and isinstance(value, list) and value:
                        base[key] = value
                    elif key == 'traits' and isinstance(value, list) and value:
                        base[key] = value
                    elif value is not None:
                        base[key] = value
                for key in identity_keys:
                    if base.get(key) in (None, '') and profile.get(key) is not None:
                        base[key] = profile.get(key)
            if profile.get('mlb_id') is not None:
                base['mlb_id'] = profile.get('mlb_id')
            base['profile_source'] = profile.get('source')
            base['profile_confidence'] = profile.get('confidence')
            if profile.get('fallback_fields'):
                base['profile_fallback_fields'] = list(profile.get('fallback_fields'))
            continue

        # New player not present in the base seed fixture.
        if zones_only:
            continue
        record = profile
        record.pop('profile_source', None)
        record.pop('profile_confidence', None)
        if record.get('id') is None:
            record['id'] = record.get('mlb_id')
        if record.get('role') in ('starter', 'pitcher') and not record.get('arsenal'):
            record['role'] = 'pitcher'
        merged.append(record)
        new_idx = len(merged) - 1
        by_name[_normalize_player_name(record.get('name'))] = new_idx
        for key in ('mlb_id', 'id'):
            if record.get(key) is not None:
                by_mlb_id[record.get(key)] = new_idx

    return merged


def load_players_seed(profiles_path=None, use_statcast_profiles: bool = False) -> list:
    """Loads authoritative 2026 players from seed_data_2026.json, optionally merged with profiles."""
    base_players = []
    if SEED_DATA_PATH.exists():
        try:
            with open(SEED_DATA_PATH, 'r', encoding='utf-8') as f:
                data = json.load(f)
            players = data.get('players', [])
            if players:
                base_players = players
        except Exception as e:
            print(f'Warning: Failed to load from {SEED_DATA_PATH}: {e}')

    resolved_profiles = None
    require_profiles = False
    if profiles_path:
        resolved_profiles = Path(profiles_path)
        require_profiles = True
    elif use_statcast_profiles:
        resolved_profiles = Path(STATCAST_PROFILES_PATH)
        require_profiles = True
    elif Path(STATCAST_PROFILES_PATH).exists():
        resolved_profiles = Path(STATCAST_PROFILES_PATH)

    if resolved_profiles is not None:
        if not resolved_profiles.exists():
            if require_profiles:
                raise FileNotFoundError(
                    f'Statcast profiles file not found: {resolved_profiles}. '
                    'Run scripts/build_player_profiles.py first.'
                )
        else:
            profile_players = load_profiles(resolved_profiles)
            zones_only = not require_profiles
            base_players = merge_players_seed(
                base_players,
                profile_players,
                zones_only=zones_only,
            )
            mode = 'zone_xwoba' if zones_only else 'full profile'
            print(
                f'Loaded {len(profile_players)} Statcast profile record(s) ({mode}) from {resolved_profiles}'
            )

    return base_players


_NUMERIC_ZONE_MAP = {
    1: 'upper-in',    2: 'upper-middle', 3: 'upper-away',
    4: 'middle-in',   5: 'heart',        6: 'middle-away',
    7: 'lower-in',    8: 'lower-middle', 9: 'lower-away',
}


def _parse_finite_xwoba(raw_xwoba):
    """Returns rounded finite float for an xwOBA value (preserving 0.0), or None."""
    if raw_xwoba is None or isinstance(raw_xwoba, bool):
        return None
    try:
        val = float(raw_xwoba)
    except (TypeError, ValueError):
        return None
    return round(val, 3) if math.isfinite(val) else None


def _resolve_zone_name(raw_name):
    """Normalizes numeric 1-9 or string zone identifiers to canonical zone names."""
    if raw_name is None or isinstance(raw_name, bool):
        return None
    if isinstance(raw_name, int) and raw_name in _NUMERIC_ZONE_MAP:
        return _NUMERIC_ZONE_MAP[raw_name]
    text = str(raw_name).strip()
    if not text:
        return None
    if text.isdigit() and int(text) in _NUMERIC_ZONE_MAP:
        return _NUMERIC_ZONE_MAP[int(text)]
    return text


def _extract_zone_xwoba_entries(player: dict) -> list:
    """Extracts xwOBA-bearing zone dicts for add_player(), ignoring SLG-only entries."""
    raw_zone_xwoba = player.get('zone_xwoba')
    raw_zones = raw_zone_xwoba if raw_zone_xwoba else (player.get('hot_zones') or player.get('zones') or [])
    entries = []

    if isinstance(raw_zones, list):
        for item in raw_zones:
            if not isinstance(item, dict) or 'xwoba' not in item:
                continue
            xwoba_val = _parse_finite_xwoba(item.get('xwoba'))
            if xwoba_val is None:
                continue
            raw_name = item.get('name')
            if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
                raw_name = item.get('zone')
            zone_name = _resolve_zone_name(raw_name)
            if zone_name is None:
                continue
            entry = dict(item)
            entry['zone'] = zone_name
            entry['xwoba'] = xwoba_val
            entries.append(entry)
    elif isinstance(raw_zones, dict) and isinstance(raw_zone_xwoba, dict) and raw_zone_xwoba:
        for raw_name, raw_xwoba in raw_zones.items():
            xwoba_val = _parse_finite_xwoba(raw_xwoba)
            zone_name = _resolve_zone_name(raw_name)
            if xwoba_val is None or zone_name is None:
                continue
            entries.append({'zone': zone_name, 'xwoba': xwoba_val})

    return entries


def reset_database() -> None:
    """Removes existing SQLite binary and WAL files."""
    for ext in ['', '-wal', '-shm', '-journal']:
        target = Path(f'{DB_PATH}{ext}')
        if target.exists():
            target.unlink()
            print(f'Removed: {target.name}')


def run_seed(
    fresh: bool = False,
    season: int = 2026,
    profiles_path=None,
    use_statcast_profiles: bool = False,
) -> None:
    if fresh:
        print('Resetting database...')
        reset_database()

    print('Initializing database schema...')
    init_db()

    raw_players = load_players_seed(
        profiles_path=profiles_path,
        use_statcast_profiles=use_statcast_profiles,
    )
    if not raw_players:
        raise RuntimeError(
            f'No player seed data found at {SEED_DATA_PATH}. '
            'Run `python3 scripts/build_seed_2026.py` to generate '
            'backend/database/seed_data_2026.json from latest_rosters.json.'
        )
    print(f'Seeding {len(raw_players)} players for season {season}...')

    team_name_map = {
        'NYY': 'New York Yankees',
        'NYM': 'New York Mets',
        'New York Yankees': 'New York Yankees',
        'New York Mets': 'New York Mets'
    }

    batting_order_counts = {}

    for p in raw_players:
        team_abbr = p.get('team', 'NYY')
        team_full = team_name_map.get(team_abbr, 'New York Yankees')
        pos = p.get('position', 'DH')
        is_pitcher = pos in ('P', 'SP', 'RP', 'CP') or len(p.get('arsenal', [])) > 0
        role = p.get('role') or ('pitcher' if is_pitcher else 'batter')

        if not is_pitcher:
            order = batting_order_counts.get(team_full, 0) + 1
            batting_order_counts[team_full] = order
            batting_order = order
        else:
            batting_order = None

        jersey_num = p.get('jersey_number', p.get('number', 99))
        jersey_num_int = int(jersey_num) if str(jersey_num).isdigit() else 99

        motion_bio = p.get('motion_bio') or {}
        vitals = p.get('vitals') or {}
        raw_ratings = p.get('ratings', {})
        arsenal = p.get('arsenal', [])
        season_stats = p.get('season_stats', {})
        live_game_stats = p.get('live_game_stats', {})
        throws = p.get('throws', 'R')
        bats = p.get('bats', 'R')

        # Extract xwOBA-bearing zones for batters (legacy SLG-only entries ignored)
        zones_list = _extract_zone_xwoba_entries(p)

        traits_list = p.get('traits', [])

        pid, is_created = add_player(
            id=p.get('id'),
            name=p.get('name', 'Player'),
            team=team_abbr,
            team_name=team_full,
            position=pos,
            jersey_number=jersey_num_int,
            number=str(jersey_num_int),
            role=role,
            throws=throws,
            bats=bats,
            motion_bio=motion_bio,
            vitals=vitals,
            ratings=raw_ratings,
            arsenal=arsenal,
            pitch_arsenal=arsenal,
            season_stats=season_stats,
            live_game_stats=live_game_stats,
            hot_zones=zones_list,
            zones=zones_list,
            traits=traits_list,
            batting_order=batting_order,
            roster_status='active',
            season=season,
        )
        action = 'Added' if is_created else 'Updated'
        order_str = f' [#{batting_order}]' if batting_order else ''
        print(f'  + {action} [{pid}] #{jersey_num_int} {p.get("name")} ({pos}){order_str} -> {team_full} ({role})')

    _record_seed_metadata(
        season=season,
        profiles_applied=bool(
            profiles_path
            or use_statcast_profiles
            or Path(STATCAST_PROFILES_PATH).exists()
        ),
    )
    print('Database seeding completed successfully.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--fresh', action='store_true')
    parser.add_argument('--season', type=int, default=2026)
    parser.add_argument(
        '--profiles',
        type=str,
        default=None,
        help='Path to a generated statcast_profiles.json to merge into seed records',
    )
    parser.add_argument(
        '--use-statcast-profiles',
        action='store_true',
        help='Merge backend/database/statcast_profiles.json if present',
    )
    args = parser.parse_args()
    run_seed(
        fresh=args.fresh,
        season=args.season,
        profiles_path=args.profiles,
        use_statcast_profiles=args.use_statcast_profiles,
    )
