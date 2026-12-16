# Baseball Simulation — Expo Client

The Expo (React Native) client for the MLB Baseball Simulation, vendored into the
backend repo at `frontend/`. It renders the scoreboard, strike zone, pitch
selection, strategy decider, and at-bat outcome feed.

The authoritative simulation engine and REST API live in the repository root
(Python Flask, port `5050`). This directory contains only the client.

## Layout

```text
frontend/
├── app/                        # Expo app root (TypeScript)
│   ├── App.tsx / index.ts
│   ├── assets/                 # static resources (images, fonts)
│   ├── scripts/                # test loader script
│   └── src/
│       ├── components/         # Scorebug, StrikeZoneGrid, PitchSelector, HUD, menus
│       │   └── debug/          # Hit test launcher and error envelope banner
│       ├── screens/            # BaseballSimScreen
│       ├── services/           # HttpGameService, sessionId, game math, physics helpers
│       ├── store/              # Zustand game store
│       ├── theme/              # Design tokens
│       └── types/              # API + gameday telemetry schemas
└── docs/pitching-logic/        # physics / strategy specification
```

### Static resources

All static resources live under `frontend/app/assets/`. In `app.json`, reference
them project-root-relative as `./assets/…` (for example `"icon": "./assets/icon.png"`).

## Run

```bash
# From the repo root (recommended): boots Flask + Expo web together
./scripts/dev.sh

# Or just this client:
cd frontend/app
npm install
cp .env.example .env      # set EXPO_PUBLIC_API_URL if needed
npx expo start --web      # http://localhost:8081
```

The client always talks to the Flask API; there is no offline mode. Web defaults
to `http://localhost:5050`. Put frontend variables in `frontend/app/.env` (see
`frontend/app/.env.example`); only `EXPO_PUBLIC_*` variables are inlined into the
production bundle. Each browser tab/app launch sends a generated `X-Session-Id`
header so visitors have isolated in-memory games.

Production web build:

```bash
EXPO_PUBLIC_API_URL=https://your-api-domain.example.com npm run build:web
# outputs to frontend/app/dist/ ; add the serving origin to backend CORS_ORIGINS
```

## Physics & Documentation

The `docs/pitching-logic/` suite documents the simulation:

1. [`01_HIGH_LEVEL_OVERVIEW.md`](docs/pitching-logic/01_HIGH_LEVEL_OVERVIEW.md)
2. [`02_STATCAST_PHYSICS_AND_ARSENAL.md`](docs/pitching-logic/02_STATCAST_PHYSICS_AND_ARSENAL.md)
3. [`03_INTENT_AND_STRATEGY_MATRIX.md`](docs/pitching-logic/03_INTENT_AND_STRATEGY_MATRIX.md)
4. [`04_STRIKE_ZONE_COMMAND_AND_TARGETING.md`](docs/pitching-logic/04_STRIKE_ZONE_COMMAND_AND_TARGETING.md)
5. [`05_REACT_JS_FRONTEND_INTEGRATION.md`](docs/pitching-logic/05_REACT_JS_FRONTEND_INTEGRATION.md)
6. [`06_DATABASE_PERSISTENCE_INTEGRATION.md`](docs/pitching-logic/06_DATABASE_PERSISTENCE_INTEGRATION.md)

## Notes

- The former standalone Node prototype (`server.js` / `db.js`) and the native
  Android app were removed. The Python backend is authoritative and the Expo
  client is the interactive frontend.
- The Python backend is the only simulation engine. The former in-client mock
  engine and its runtime switch were removed.
- Seed data lives in `backend/database/seed_data.json` with the supplementary
  40-man roster in `backend/database/latest_rosters.json`; the Python seeder
  (`backend/database/seed.py`) loads it into SQLite.
