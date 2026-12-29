# MLB Baseball Simulation

An unofficial, educational baseball simulator: a Python game engine with a React Native / Expo 3D client. Play a nine-inning New York Mets vs New York Yankees game with pitch selection, swings, fielding, and running.

> Not affiliated with or endorsed by Major League Baseball. Ratings and outcomes are simulated, not real-world scouting or predictions.

## What You Can Do

- Play a nine-inning Mets vs Yankees game in the browser with a 3D field view.
- Choose pitches and targets, swing or take, and manage lineups and the pitching rotation/bullpen.
- View a box score, pitch-by-pitch feed, pitch trajectory view, and AI strategy/pitch-decider panel.
- Only the Mets and Yankees are playable. Batting-practice code exists but is hidden from the main menu.

## How It Works

```mermaid
flowchart LR
  P["Pitching"] --> B["Batting"]
  B -->|"ball in play"| F["Fielding & runners"]
  B -->|"whiff / foul"| G["Game state"]
  F --> G
  G -.->|"next pitch"| P
```

Each pitch separates **Strategy → Intent → Execution → Result**: the pitcher chooses a pitch/zone, the batter chooses swing/take and aim, contact or a miss is resolved, fielders and runners react, and one game engine updates count, outs, bases, score, and lineup. Strikes and balls come from where the ball actually arrives relative to the strike zone.

## Data and Limitations

- **Rosters:** 74 players (40 Mets, 34 Yankees) from a fixed 2026-11-17 MLB Stats API 40-man snapshot (`backend/database/seed_data_2026.json`). Eight keep hand-tuned profiles; 66 use deterministic approximations from 2026 stats — not official scouting ratings.
- **Database:** `backend/database/mlb.db` auto-seeds and refreshes when the seed checksum changes (`AUTO_SEED=0` disables this). The roster snapshot is not refreshed automatically.
- **Optional Statcast tooling:** Offline scripts in `scripts/` can fetch public Baseball Savant data and generate player profiles; they never run at runtime and are opt-in via `backend/database/seed.py --use-statcast-profiles`.
- **Simplified models:** Pitch flight uses an analytical arc (not a full Magnus-force solver); bat contact and batted-ball flight use approximate swept-cylinder and drag/gravity/bounce models. Core contact baserunning and fielding are modeled (extra-base hits, throws/relays/cutoffs, throwing errors, tag-ups, force outs, fielder's choices, double plays, and runner speed/arm timing), but steals, pickoffs, wild pitches/passed balls, balks, user baserunning controls, and 3D runner/throw animations are not implemented.
- **Scope:** Deterministic for a given seed and inputs, not real-game prediction. Games are in-memory single-game sessions on one backend worker, with no accounts, multiplayer, or persistent saves.

## Quickstart

Requires Python 3.11+ and Node.js 22.7+.

```bash
# Backend (Flask API on http://localhost:5050)
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
python3 backend/database/seed.py --fresh   # optional; auto-seeding runs on first start
python main.py

# Frontend (Expo web on http://localhost:8081), in another terminal
cd frontend/app
npm install
cp .env.example .env
npx expo start --web
```

Or start both with `./scripts/dev.sh`.

## Tests

```bash
./scripts/run_tests.sh          # backend pytest suite
cd frontend/app && npm test && npm run build
```

Tests are offline by default; the optional live Savant smoke test requires `RUN_LIVE_DATA_TESTS=1`.

## Project Layout

- `backend/engine/` — pitching, batting, fielding physics, and game state.
- `backend/api/` — Flask routes and session state.
- `backend/database/` — seeds, SQLite schema, and roster cache.
- `frontend/app/` — React Native / Expo 3D client.
- `scripts/` — seeding, roster fetching, optional Statcast tooling, and helpers.
- `tests/` — backend tests; frontend tests live beside source files.
- `docs/` & `frontend/docs/` — architecture, pitching physics, and integration notes.
