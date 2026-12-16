# MLB Baseball Simulation

A deterministic Major League Baseball simulation engine featuring Statcast aerodynamics, count leverage sequencing, and hybrid SQLite/JSON player persistence, with a vendored React Native Expo client.

```text
[ Expo Client ] (Web / iOS / Android, port 8081)
      │  HTTP REST + X-Session-Id header (CORS enabled)
      ▼
[ Flask Backend ] (port 5050: main.py / wsgi.py)
      ├──► Statcast simulation engines (pitching, batting, fielding)
      └──► SQLite data layer (mlb.db: rosters, ratings, pitch arsenals)
```

## Quickstart

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# Optional: auto-seed runs on startup when mlb.db is missing/empty.
# To seed explicitly (Yankees & Mets rosters):
python backend/database/seed.py --fresh

# Start the Flask API server (dev)
python main.py          # http://0.0.0.0:5050
```

Configuration is read from process environment variables. Flask does not auto-load a `.env` file; export variables in your shell or set them in your deployment platform. See `.env.example` for the full list.

### Frontend (vendored Expo client)

```bash
cd frontend/app
npm install
cp .env.example .env    # set EXPO_PUBLIC_API_URL if not http://localhost:5050
npx expo start --web    # http://localhost:8081
```

Or from the repo root: `./scripts/dev.sh` boots Flask + Expo web together.

Each client tab/app launch sends a generated `X-Session-Id` header so each visitor gets an isolated in-memory game. Requests without the header fall back to a shared `default` session (for curl/tests).

### Tests

```bash
./scripts/run_tests.sh
# or:
pytest -n auto tests/
cd frontend/app && npm test && npm run build
```

## Sessions & API

- Sessions are stored in memory per Flask process with per-session locks, bounded LRU eviction, and a TTL. Configure with `MAX_SESSIONS` (default `500`) and `SESSION_TTL_SECONDS` (default `7200`).
- **In-memory sessions require a single worker process.** Use `--workers 1 --threads 4` (as in `Procfile`/`Dockerfile`). Running multiple Gunicorn workers splits sessions and loses active games between requests; move session state to a shared store before scaling workers.
- Game state is intentionally in-memory and resets on process restart; refresh keeps the current game within the same session.
- Invalid `X-Session-Id` values (must match `[A-Za-z0-9_-]{1,64}`) return `400`.

Key endpoints:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health check & active-game status for the caller's session |
| `GET` | `/api/state` | Full game state, active batter/pitcher, lineups & rotations |
| `POST` | `/api/start_game` | Initializes a new 9-inning game instance for the session |
| `POST` | `/api/pitch/throw` | Stage 1: produces pitch delivery/flight telemetry |
| `POST` | `/api/pitch/resolve` | Stage 2: resolves batter decision/swing against the pending pitch |
| `POST` | `/api/pitch` | Legacy combined single-call pitch execution |
| `POST` | `/api/sim_at_bat` | Fast-forwards current at-bat to completion |
| `POST` | `/api/reset` | Resets the session game and reloads fresh rosters |
| `POST` | `/api/swap_lineup` / `/api/swap_rotation` | Swap batting order / starting rotation |
| `GET` | `/api/teams`, `/api/teams/selection`, `/api/rosters` | Team metadata and rosters |
| `POST` | `/api/debug/hit` | Debug hit solver; gated by `ENABLE_DEBUG_ROUTES=1` (or Flask debug/testing) |

## Production deployment

Environment variables (see `.env.example`):

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `PORT` | `5050` | HTTP port |
| `HOST` | `0.0.0.0` | Flask dev bind host |
| `FLASK_DEBUG` | `0` | Keep `0` in production |
| `ENABLE_DEBUG_ROUTES` | `0` | Enables `/api/debug/hit`; keep off in production |
| `AUTO_SEED` | `1` | Seeds SQLite on startup when missing/empty; set `0` for pre-seeded read-only volumes |
| `CORS_ORIGINS` | local Expo origins | Comma-separated exact frontend origins; set to your deployed frontend URL |
| `MAX_SESSIONS` | `500` | Max concurrent in-memory sessions |
| `SESSION_TTL_SECONDS` | `7200` | Idle session expiry |

Run the backend with Gunicorn (single worker required for in-memory sessions):

```bash
gunicorn --workers 1 --threads 4 --bind 0.0.0.0:${PORT:-5050} wsgi:app
```

`Procfile` and `Dockerfile` provide the same command. Auto-seed needs a writable `backend/database/` directory (the container runs as root on an ephemeral writable layer; provide a volume if you want the seeded DB to persist). Build the frontend web app with:

```bash
cd frontend/app
EXPO_PUBLIC_API_URL=https://your-api-domain.example.com npm run build:web
# static output in frontend/app/dist/ ; serve it over HTTPS and add its origin to CORS_ORIGINS
```

`EXPO_PUBLIC_*` values are inlined at build time. Only `EXPO_PUBLIC_*` variables are exposed to the client bundle; put frontend values in `frontend/app/.env` (see `frontend/app/.env.example`).

### Debug tooling

- Backend `/api/debug/hit` returns `404` unless `ENABLE_DEBUG_ROUTES=1`, `FLASK_DEBUG=1`, or Flask testing mode is active.
- Frontend `<HitTestLauncher>` is shown only when `__DEV__` is true or `EXPO_PUBLIC_ENABLE_DEBUG_TOOLS=true`.

## Notes

- Design notes live under `docs/` in the working checkout (not tracked in git).
- The Python backend is the only simulation engine; the former mock engine and dev menu were removed.
