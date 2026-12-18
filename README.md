# MLB Baseball Simulation

A deterministic baseball simulation engine built from Statcast-calibrated inputs, explicit baseball decision logic, and shared physics contracts, with a vendored React Native / Expo 3D broadcast client.

The engine is organized around one causal chain — **Strategy → Intent → Execution → Result** — and separates static **Cold Path** setup from the per-pitch **Hot Path**.

---

## How One Pitch Flows Through the Engines

```mermaid
flowchart LR
  Client["Expo Client"]
  API["Flask API"]
  GE["GameEngine\nstate + single commit"]
  OR["PitchFlowOrchestrator"]
  PE["PitchingEngine"]
  BE["BattingEngine"]
  FP["Fielding & Physics"]

  Client -->|"1 · throw"| API --> GE --> OR --> PE
  PE -->|"realized delivery"| OR -->|"pitch telemetry"| GE --> API -->|"animate pitch"| Client
  Client -->|"2 · resolve"| API --> GE --> OR --> BE
  BE -->|"contact"| OR
  OR -->|"if in play"| FP -->|"play result"| OR
  OR -->|"resolved activity"| GE -->|"StateDiff"| API --> Client
```

`GameEngine` owns game state and the single commit. `PitchFlowOrchestrator` sequences the two phases and passes data between the pitching, batting, and fielding/physics engines; only the resolved result changes count, outs, bases, score, or lineup.

**Two-phase pitch contract:**
- **Stage 1 (`POST /api/pitch/throw`)** runs `GameEngine → PitchFlowOrchestrator → PitchingEngine` and returns delivery telemetry. The client animates the ball and waits for the batter.
- **Stage 2 (`POST /api/pitch/resolve`)** runs the batter decision/swing through `BattingEngine`, then fielding physics if the ball is in play, applies a single `StateDiff`, and returns the updated game state.

**The core rule:** `GameEngine` is the only component that mutates game state (`balls`, `strikes`, `outs`, `bases`, `score`, `lineups`). `PitchingEngine`, `BattingEngine`, fielding physics, and `PitchFlowOrchestrator` calculate outcomes; `state_mutator` applies them through one commit boundary.

---

## Strategy → Intent → Execution → Result

Each layer is separate so show *why* an outcome happened.

### Pitcher

- **Strategy:** team pitching plan, game flow (inning/score/outs/count/runners), platoon matchup, pitch arsenal, pitcher confidence/stamina, and manager overrides.
- **Intent:** pitch target intent (`STRIKE` / `CHASE` / `WASTE`) plus zone/custom target.
- **Execution:** release timing, command dispersion, realized velocity, break/shape, spin, and delivery location.
- **Result:** the realized ball position is classified geometrically as a strike or ball against the rulebook zone; the pitch is recorded in the sequence and pitcher stats.

### Batter

- **Strategy:** team approach, game flow, hitter hot/cold zones, platoon matchup, swing/take tendencies, and manager or player approach.
- **Intent:** swing/take plan and timing/charge target.
- **Execution:** swing path, bat timing, and bat-ball collision.
- **Result:** contact type (whiff / foul / in play), exit velocity, launch angle, and spray angle; if the ball is in play, fielding reaction, route, glove reach, throw flight, runner timing, and the resulting `StateDiff`.

Strikes and balls are never scripted: they are derived from where the ball actually ends up. The pitcher's Stage 1 delivery and the batter's Stage 2 reaction feed the same fielding physics and single state commit.

---

## Cold Path vs. Hot Path

- **Cold Path (load / mound entry / substitution):** `seed_data_2026.json` (full 2026 NYM/NYY rosters built from `latest_rosters.json` plus curated profile overrides) seeds SQLite; `RosterStore.warmup()` hydrates players into normalized ratings and physical units; `lineup.py` builds a 9-man lineup with batting order 1–9; `ActivePitcherState`, baseline arsenals, `ActiveDefense`, team strategies, and 13-zone hot/cold profiles are cached once per session.
- **Hot Path (every pitch):** engines read cached baselines and evaluate only live state — count/fatigue/confidence/effectiveness, pitch execution, swing/contact physics, trajectory/intercept/throw/runner timing, and state mutation. No raw roster parsing or heavy setup per pitch.

---

## Statcast-Calibrated Realism

Public baseball/Statcast-style data provides the empirical backbone (not a live feed):

### Where the data comes from

- **`seed_data_2026.json`** — authoritative runtime seed containing the full official 2026 40-man rosters for the Mets (40 players) and Yankees (34 players). Generated offline by `scripts/build_seed_2026.py` from the committed 2026-11-17 `latest_rosters.json` snapshot plus curated gameplay overrides for matching players (Nolan McLean, Aaron Judge, Juan Soto, Giancarlo Stanton, Francisco Lindor, Gerrit Cole, Kodai Senga, Sean Manaea). All players carry official identity (team, jersey, handedness, bio vitals) and mapped 2026 season stats; non-curated players receive deterministic derived ratings and engine-compatible arsenals/motion profiles.
- **`seed_data.json`** — curated offline fixture/overrides for the original 10 core Yankees/Mets players containing tuned ratings, arsenals, hot/cold zones, traits, and game-sample stats. It is never modified by pipelines; `scripts/build_seed_2026.py` uses it as local overrides for matched 2026 players. It is retained for generator input and data-pipeline regression tests.
- **`latest_rosters.json`** — committed official MLB Stats API 2026 40-man snapshot (`fetched_at` 2026-11-17, source `https://statsapi.mlb.com/api/v1/teams/{147,121}/roster?rosterType=40Man&hydrate=person(stats(type=season))`), including bio data, positions, handedness, height/weight, strike-zone dimensions, and 2026 season stats. Rebuild the roster seed with `python3 scripts/build_seed_2026.py` after refreshing this snapshot.
- **Raw Statcast ingestion (optional, offline-cached)** — `scripts/fetch_statcast.py` fetches pitch-level Baseball Savant rows in monthly chunks (via `pybaseball.statcast()` with a direct Savant CSV fallback) into gitignored `data/raw/statcast/season=YYYY/month=MM/*.parquet` (CSV fallback when `pyarrow` is unavailable) plus `manifest.json` with query, row count, checksum, and schema version. Chunks are resumable and reusable with `--offline`.
- **Generated profiles** — `scripts/build_player_profiles.py` normalizes units/signs (Savant `pfx_x`/`pfx_z` ft→in, LHP glove-side mirror, induced vertical break), computes league baselines and per-player pitcher/batter profiles, and writes `backend/database/statcast_profiles.json` (with sample sizes, confidence, and fallback metadata). `scripts/validate_statcast.py` compares empirical baselines against seeded ~2,000-PA simulations and writes `backend/database/statcast_calibration.json`, flagging out-of-band deltas and below-threshold players.
- **`mlb.db` (SQLite)** — downstream of `seed_data_2026.json`: `backend/database/seed.py` initializes the schema and loads the 2026 rosters (or, opt-in, merges generated profile records with `--profiles PATH` / `--use-statcast-profiles`, preserving 2026 identity fields). SQLite stores seed version/checksum metadata, so local databases built from an older seed are automatically re-seeded on startup when `AUTO_SEED` is enabled (set `AUTO_SEED=0` to opt out). `RosterStore.warmup()` reads SQLite only; runtime `latest_rosters.json` supplementation has been removed.
- **Pitch-level Statcast fields** are not fetched live at Flask runtime. "Statcast-calibrated" means derived profiles and physics models are calibrated to baseball-like distributions; generated Statcast profiles remain opt-in via `seed.py --use-statcast-profiles` after validation gates pass.

### Running the offline-friendly data pipeline

```bash
# Rebuild the authoritative 2026 rosters from the committed snapshot (stdlib only, deterministic)
python3 scripts/build_seed_2026.py
python3 backend/database/seed.py --fresh   # auto-seed also migrates stale mlb.db on startup

pip install -r scripts/requirements-data.txt   # optional data-only tooling (pandas/numpy/pyarrow/pybaseball)

# 1. Fetch raw Savant chunks (defaults to 2025-2026 regular-season windows; use --offline for cached runs)
python scripts/fetch_statcast.py --seasons 2025,2026 --team-ids NYY,NYM
# or: python scripts/fetch_statcast.py --start-date 2026-05-01 --end-date 2026-05-31 --player-ids 592450

# 2. Build profiles + league baselines (never modifies seed_data.json or seed_data_2026.json)
python scripts/build_player_profiles.py

# 3. Validate against seeded simulations (writes statcast_calibration.json)
python scripts/validate_statcast.py --sim-pa 2000

# 4. Opt-in Statcast profile adoption on top of the 2026 roster seed
python backend/database/seed.py --fresh --use-statcast-profiles
# or: python backend/database/seed.py --fresh --profiles path/to/statcast_profiles.json
```

Raw pulls are chunked with retry/backoff and should be kept modest for Savant rate limits; `RUN_LIVE_DATA_TESTS=1 python3 -m pytest tests/data_pipeline/test_fetch.py -k live` runs an opt-in live smoke test. Default tests never touch the network (golden fixture: `tests/data_pipeline/fixtures/savant_sample.csv`). Provenance (`source`, `fetched_at`, `date_range`, `row_count`, `schema_version`) is recorded in manifests and artifacts; raw `data/raw/` stays out of git.

- **Player/arsenal inputs used by the engines:** exit velocity / launch angle / spray, whiff/chase/zone/ground-ball rates, stuff+ / run value, pitch velocity/spin/axis/HB/IVB, break rating, command/control, hot/cold zone slugging maps, sprint speed, reaction time, glove reach, and arm traits.
- **Physics:** deterministic pitch delivery + command dispersion, swept-cylinder bat-ball collision (`Bat.resolve_swing`), closed-form drag/lift/spin batted-ball flight (`ball_flight.py`), fielder pursuit/intercept, throw flight, and runner timing.
- **Calibration:** seeded distribution tests check realistic K%/BB%/HR%/BABIP bands alongside exact physics/geometry regression tests; the frontend mirrors shared pitch-path contracts (`pitchPath.ts`) for visual parity.

---

## Quickstart

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# Auto-seed runs on startup if mlb.db is missing, empty, or built from an older seed version.
# To seed explicitly (full 2026 Mets & Yankees 40-man rosters):
python3 scripts/build_seed_2026.py   # regenerate seed_data_2026.json if needed
python backend/database/seed.py --fresh

python main.py          # http://0.0.0.0:5050
```

### Frontend

```bash
cd frontend/app
npm install
cp .env.example .env    # EXPO_PUBLIC_API_URL defaults to http://localhost:5050
npx expo start --web    # http://localhost:8081
```

Or from the repo root: `./scripts/dev.sh` boots Flask + Expo web together.

### Tests

```bash
./scripts/run_tests.sh
# or:
pytest -n auto tests/
cd frontend/app && npm test && npm run build
```

---

## Sessions, API & Production Notes

- Each client tab/app launch sends a generated `X-Session-Id` header for an isolated in-memory game; requests without the header use a shared `default` session.
- Sessions use per-session locks, bounded LRU eviction, and TTL (`MAX_SESSIONS=500`, `SESSION_TTL_SECONDS=7200`).
- **In-memory sessions require a single worker process** (`--workers 1 --threads 4`, as in `Procfile`/`Dockerfile`). Multiple workers split sessions; use a shared store before horizontal scaling.
- Game state resets on process restart; refresh keeps the game within the same session.
- Invalid `X-Session-Id` values (`[A-Za-z0-9_-]{1,64}`) return `400`.

Key endpoints:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health & active-game status for session |
| `GET` | `/api/state` | Full game state, batter/pitcher, lineups, rotations |
| `POST` | `/api/start_game` | Initialize a new 9-inning game for the session |
| `POST` | `/api/pitch/throw` | Stage 1: pitch delivery telemetry |
| `POST` | `/api/pitch/resolve` | Stage 2: batter reaction → outcome & state update |
| `POST` | `/api/pitch` | Legacy combined single-call pitch execution |
| `POST` | `/api/sim_at_bat` | Fast-forward current at-bat |
| `POST` | `/api/reset` | Reset session game and reload rosters |
| `POST` | `/api/swap_lineup` / `/api/swap_rotation` | Edit lineup / rotation |
| `GET` | `/api/teams`, `/api/teams/selection`, `/api/rosters` | Team metadata and rosters |
| `POST` | `/api/debug/hit` | Debug hit solver; gated by `ENABLE_DEBUG_ROUTES=1` |

Configuration uses environment variables (see `.env.example`): `PORT`, `HOST`, `FLASK_DEBUG`, `ENABLE_DEBUG_ROUTES`, `AUTO_SEED`, `CORS_ORIGINS`, `MAX_SESSIONS`, `SESSION_TTL_SECONDS`. Flask does not auto-load `.env`; export variables or set them in your deployment platform.

Production backend:

```bash
gunicorn --workers 1 --threads 4 --bind 0.0.0.0:${PORT:-5050} wsgi:app
```

Production web client:

```bash
cd frontend/app
EXPO_PUBLIC_API_URL=https://your-api-domain.example.com npm run build:web
# static output in frontend/app/dist/; add its origin to CORS_ORIGINS
```

`EXPO_PUBLIC_*` values are inlined at build time; put frontend values in `frontend/app/.env` (see `frontend/app/.env.example`). Backend `/api/debug/hit` returns `404` unless `ENABLE_DEBUG_ROUTES=1`, `FLASK_DEBUG=1`, or testing mode is active; `<HitTestLauncher>` shows only when `__DEV__` is true or `EXPO_PUBLIC_ENABLE_DEBUG_TOOLS=true`.
