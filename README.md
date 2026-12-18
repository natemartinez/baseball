# MLB Baseball Simulation

An unofficial, educational baseball simulator: a Python game engine with a 3D React Native / Expo client. You can call pitches, swing, and watch the ball, fielders, and runners resolve a full nine-inning game between the New York Mets and New York Yankees.

> Not affiliated with or endorsed by Major League Baseball. Team and player names are used for an unofficial fan simulation; player ratings and outcomes are simulations, not real-world scouting or predictions.

---

## What You Can Do

- Play a nine-inning Mets vs Yankees game in the browser with a 3D field view.
- Choose pitches, set targets, and time your swing (or let the CPU handle decisions).
- Manage lineups and the starting rotation/bullpen.
- Open a box score, pitch-by-pitch feed, 3D pitch trajectory viewer, and AI strategy/pitch-decider panel.

The playable teams and rosters are limited to the Mets and Yankees. Batting-practice components and endpoints remain in the codebase but are not currently exposed in the main settings menu.

---

## How a Pitch Works

Each pitch follows one sequence:

```mermaid
flowchart LR
  P["Pitching\nwho, what, where"] --> B["Batting\nswing or take"]
  B -->|"ball in play"| F["Fielding & runners\nball flight, throws, outs"]
  B -->|"whiff or foul"| G["Game state\ncount, outs, bases, score"]
  F --> G
  G -.->|"next pitch"| P
```

In plain terms:

1. **The pitcher decides** what to throw and where (pitch type, zone, intent).
2. **The batter decides** whether to swing and where/when to aim.
3. **If contact happens**, the ball gets an exit velocity, launch angle, and spray direction; fielders pursue it, throw to a base, and runners advance.
4. **One game engine** applies the result to count, outs, bases, score, and lineup.

Strikes and balls are not hard-coded outcomes. The pitch arrives at a real location, and it is called a strike or ball by comparing that location with the strike-zone boundaries.

### Design idea: Strategy → Intent → Execution → Result

The engine keeps those four layers separate so it is clear why something happened:

- **Strategy:** game situation, player traits/ratings, and manager/player approach.
- **Intent:** what the pitcher or batter is trying to do (for example, target a zone or swing/take).
- **Execution:** the actual delivery or swing and any natural variation/dispersion.
- **Result:** the physical outcome and the resulting state change.

For performance, static data is prepared once ("cold path"), while each pitch updates only live game state ("hot path").

---

## Data: Where It Comes From and What Is Approximate

Honesty matters here: this is a simulation built on a fixed offline data snapshot, not a live MLB feed.

- **`backend/database/seed_data_2026.json`** — runtime rosters: **40 Mets and 34 Yankees** from the official 2026 40-man snapshot in `latest_rosters.json` (fetched 2026-11-17 from the MLB Stats API). `scripts/build_seed_2026.py` builds this file offline and deterministically. It also maps 2026 season stats and player identity (team, jersey, handedness, height/weight, strike zone).
- **Curated vs. derived player profiles** — 8 players that also exist in the original `seed_data.json` keep hand-tuned gameplay ratings/arsenals/zone profiles (Nolan McLean, Aaron Judge, Juan Soto, Giancarlo Stanton, Francisco Lindor, Gerrit Cole, Kodai Senga, Sean Manaea). The remaining 66 players receive **deterministic approximate profiles** derived from their 2026 season stats, position, and handedness — these are not official scouting grades.
- **`backend/database/latest_rosters.json`** — committed Stats API snapshot used as the roster source. It is not refreshed automatically; to update, replace/refresh the snapshot and run `python3 scripts/build_seed_2026.py`.
- **`backend/database/mlb.db`** — local SQLite database created from `seed_data_2026.json`. The app auto-seeds it on startup if missing, empty, or built from an older seed checksum (`AUTO_SEED=0` disables auto-seeding). Runtime roster loading reads SQLite only.
- **Optional Statcast tooling** (`scripts/fetch_statcast.py`, `build_player_profiles.py`, `validate_statcast.py`) can download public Baseball Savant data into a gitignored offline cache, derive player profiles, and compare them with seeded simulations. It is **not required to run the app**, nothing is fetched at runtime, and generated Statcast profiles are opt-in via `seed.py --use-statcast-profiles`.

### Model and Scope Limitations

- Pitch flight uses a **simplified analytical curve** driven by release point, target location, gravity, and supplied horizontal/vertical break. It is **not a full Magnus-force / spin-capture solver**.
- Bat-ball contact uses an approximate swept-cylinder collision; batted-ball flight uses simplified drag, gravity, bounce, and roll approximations — not a full aerodynamic simulation.
- Fielding routes, throws, runner timing, injuries/weather/park effects, and substitutions are simplified or absent.
- Results are deterministic given the same seed and inputs; they are not predictions of real games.
- Games are single-process in-memory sessions (no accounts, multiplayer, or permanent save data). Restarting the server resets active games, and the backend runs as a single worker.

---

## Quickstart

Requirements: Python 3.11+ (tested on 3.13), Node.js 20+ (tested on 24), and npm.

### 1. Backend (Flask API)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# Optional: explicitly seed the 2026 rosters; otherwise auto-seeding runs on first start.
python backend/database/seed.py --fresh

python main.py          # http://localhost:5050
```

### 2. Frontend (Expo web client)

```bash
cd frontend/app
npm install
cp .env.example .env    # EXPO_PUBLIC_API_URL defaults to http://localhost:5050
npx expo start --web    # http://localhost:8081
```

Or start both from the repo root:

```bash
./scripts/dev.sh
```

---

## Tests

```bash
./scripts/run_tests.sh          # backend suite (pytest)
# or:
pytest -n auto tests/

cd frontend/app
npm test && npm run build       # frontend tests + TypeScript check
```

Default tests are offline (they use fixtures, not live network calls). The optional live Savant smoke test runs only with `RUN_LIVE_DATA_TESTS=1`.

---

## Project Layout

- `backend/engine/` — game rules and simulation engines for pitching, batting, fielding/physics, and state updates.
- `backend/api/` — Flask routes and per-session game state.
- `backend/database/` — seed data, seed builder inputs, SQLite schema, and roster cache.
- `frontend/app/` — React Native / Expo 3D client (also builds for web).
- `scripts/` — seeding, roster fetching, optional Statcast data pipeline, and dev/test helpers.
- `tests/` — backend simulation/API/database tests; frontend tests live beside source files under `frontend/app/src`.

---

## Selected API Endpoints (for Developers)

The bundled client talks to the Flask API. Requests can include an `X-Session-Id` header to keep separate game sessions isolated.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health and active-game status for the session |
| `GET` | `/api/state` | Current game state, batter/pitcher, lineups, rotations |
| `POST` | `/api/start_game` | Start a new nine-inning game |
| `POST` | `/api/pitch/throw` | Start a pitch: delivery/ball flight telemetry |
| `POST` | `/api/pitch/resolve` | Batter decision/swing and play resolution |
| `POST` | `/api/pitch` | Legacy combined pitch call |
| `POST` | `/api/sim_at_bat` | Fast-forward the current at-bat |
| `POST` | `/api/reset` | Reset the session game and reload rosters |
| `POST` | `/api/swap_lineup` / `/api/swap_rotation` | Edit lineup or rotation order |
| `GET` | `/api/teams`, `/api/teams/selection`, `/api/rosters` | Team metadata and rosters |
| `POST` | `/api/debug/hit` | Debug hit solver (disabled unless `ENABLE_DEBUG_ROUTES=1`) |

Environment configuration is documented in `.env.example` (backend) and `frontend/app/.env.example` (client).
