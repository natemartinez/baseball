# MLB Baseball Simulation

A deterministic baseball simulation engine built from Statcast-calibrated inputs, explicit baseball decision logic, and shared physics contracts, with a vendored React Native / Expo 3D broadcast client.

The engine is organized around one causal chain — **Strategy → Intent → Execution → Result** — and separates static **Cold Path** setup from the per-pitch **Hot Path**.

---

## How One Pitch Flows Through the Engines

```mermaid
flowchart TD
  Client["Expo Client\nHUD · Pitch Selector · 3D Field"]
  API["Flask API\nX-Session-Id → SessionState"]
  GE["GameEngine\nstate manager & single mutation boundary"]
  OR["PitchFlowOrchestrator\ntwo-phase pitch state machine"]
  PE["PitchingEngine\nstrategy · intent · delivery execution"]
  BE["BattingEngine\ndecision · bat collision · contact outcome"]
  FP["Fielding & Physics\nball_flight · fielder_intercept · throw · runner timing"]
  STATE["state_mutator\nStateDiff → GameEngine._commit"]
  SER["Serialization\npacket_builder · state_payload · arsenal_payload"]
  DATA["RosterStore — Cold Path\nplayers · lineups · strategies · hot/cold zones · baselines"]

  Client -->|"POST /api/pitch/throw\npitch + target + timing"| API
  API -->|"throw_pitch(...)"| GE
  GE -->|"PitchContext · intent · target"| OR
  OR -->|"PitchContext / CountSnapshot"| PE
  PE -->|"delivery telemetry\nvelocity · break/shape · realized plate location\nstrike/ball · release point"| OR
  OR -->|"PendingPitch + Stage 1 packet"| GE
  GE --> SER
  SER -->|"pitch telemetry & flight"| API
  API -->|"animate ball / trail\nawait batter action"| Client

  Client -->|"POST /api/pitch/resolve\ndecision / SwingInput"| API
  API -->|"resolve_pitch(...)"| GE
  GE -->|"resolve pending pitch"| OR
  OR -->|"BatterReaction + PitchContext"| BE
  BE -->|"BatterActivity\nwhiff / foul / in-play\nEV · launch angle · spray angle"| OR
  OR -->|"contact + launch\n(if in play)"| FP
  FP -->|"batted-ball flight\nintercept · throw · runner timing"| OR
  OR -->|"resolved activity"| GE
  GE -->|"StateDiff: count · outs · bases\nscore · lineup · game over"| STATE
  STATE -->|"single state update"| GE
  GE --> SER
  SER -->|"updated state + outcome\nnext batter / play result"| API
  API --> Client

  DATA -.->|"cached Cold Path baselines"| GE
  DATA -.-> PE
  DATA -.-> BE
  DATA -.-> FP
```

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

- **Cold Path (load / mound entry / substitution):** `seed_data.json` and `latest_rosters.json` seed SQLite; `RosterStore.warmup()` hydrates players into normalized ratings and physical units; `lineup.py` builds a 9-man lineup with batting order 1–9; `ActivePitcherState`, baseline arsenals, `ActiveDefense`, team strategies, and 13-zone hot/cold profiles are cached once per session.
- **Hot Path (every pitch):** engines read cached baselines and evaluate only live state — count/fatigue/confidence/effectiveness, pitch execution, swing/contact physics, trajectory/intercept/throw/runner timing, and state mutation. No raw roster parsing or heavy setup per pitch.

---

## Statcast-Calibrated Realism

Public Statcast-style data provides the empirical backbone (not a live feed):

- **Player/arsenal inputs:** exit velocity / launch angle / spray, whiff/chase/zone/ground-ball rates, stuff+ / run value, pitch velocity/spin/axis/HB/IVB, break rating, command/control, hot/cold zone slugging maps, sprint speed, reaction time, glove reach, and arm traits.
- **Physics:** deterministic pitch delivery + command dispersion, swept-cylinder bat-ball collision (`Bat.resolve_swing`), closed-form drag/lift/spin batted-ball flight (`ball_flight.py`), fielder pursuit/intercept, throw flight, and runner timing.
- **Calibration:** seeded distribution tests check realistic K%/BB%/HR%/BABIP bands alongside exact physics/geometry regression tests; the frontend mirrors shared pitch-path contracts (`pitchPath.ts`) for visual parity.

---

## Quickstart

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

# Auto-seed runs on startup if mlb.db is missing/empty.
# To seed explicitly (Yankees & Mets):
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
