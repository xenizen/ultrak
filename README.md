# UltraK

A single-board kanban app with four columns (Planning, Working, Reviewing, Deployed) and
two swimlanes (On Track, Risk). The board flags late work as Risk and celebrates work that
finishes early.

Stack: FastAPI + SQLAlchemy 2 + Alembic on Python 3.12, React + Vite + TypeScript, PostgreSQL 16.

## Run it

```sh
docker compose up --build
```

- Board: http://localhost:5173
- API docs: http://localhost:8000/docs
- Health check: http://localhost:8000/api/health

The API container applies the database migrations on start, which also seed the single board.
Code in `backend/app` and `frontend/src` reloads on save.

## Develop without Docker

You need Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22 and a PostgreSQL 16 database.
`docker compose up db` gives you the database on its own.

```sh
# API
cd backend
cp .env.example .env          # edit DATABASE_URL if needed
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload

# Web app (in another terminal); /api is proxied to http://localhost:8000
cd frontend
npm install
npm run dev
```

## Tests

```sh
# Backend: needs an empty PostgreSQL database. The tests rebuild its schema from the migrations.
cd backend
DATABASE_URL=postgresql+psycopg://ultrak:ultrak@localhost:5432/ultrak_test uv run pytest
uv run ruff check . && uv run ruff format --check .

# Frontend
cd frontend
npm test && npm run lint && npm run build

# End to end: needs the stack running (docker compose up). Drags a card across the board.
cd frontend
npx playwright install chromium   # once
npm run e2e
```

CI (`.github/workflows/ci.yml`) runs all of these on every pull request, checks that the
migrations match the models (`alembic check`), and starts the whole stack with
`docker compose up --wait` to confirm it comes up.

## Using the board

- **+ Card** in Planning creates a card. It opens in the detail panel on the right, where you
  edit Hero, Why, What, How, When (days), However and Blocked, read and add notes, see the
  card's moves, and delete it.
- Drag a card to any cell, or use its **Move to** menu. With a keyboard, focus a card, press
  space to pick it up, use the arrow keys, and press space again to drop it.
- Type your name in the header. It is shown on your notes and in each card's move history.

## API

Interactive docs are at `/docs`. The main calls:

| Method | Path | Does |
| --- | --- | --- |
| GET | `/api/board` | The board, cards grouped by column and lane |
| POST | `/api/cards` | Create a card (Planning, On Track, at the bottom) |
| GET | `/api/cards/{id}` | One card with notes, move history and risk history |
| PATCH | `/api/cards/{id}` | Edit title, hero, why, what, how, when_days, however, blocked |
| DELETE | `/api/cards/{id}` | Delete a card |
| POST | `/api/cards/{id}/move` | Move to a column, lane and position |
| POST | `/api/cards/{id}/comments` | Add a note |

Working with agents such as Claude:

- **Keys.** Every card has a short key such as `UK-42`.
- **Who acted.** Send `X-UltraK-Source` (`web`, `api` or `claude`) and `X-UltraK-Actor` (a
  name). Cards, notes and moves record them. Without headers the source is `api`.
- **No lost updates.** Every card has a `version` that goes up on each edit or move. Send it
  with PATCH, move or DELETE (`?version=`); if the card changed since, the API answers
  `409 version_conflict` instead of overwriting.
- **Clear errors.** Refusals return `{"code": "...", "message": "..."}`, for example
  `field_not_editable` when PATCH names `column`, `lane` or a server timestamp.

## Layout

```
backend/
  app/            FastAPI app: board and card endpoints, errors, actor headers, models, schemas
  alembic/        Migrations: 0001 schema, 0002 seeds the board, 0003 keys, sources, versions
  tests/          pytest suite (runs against real PostgreSQL)
frontend/
  src/            React app (board, drag and drop, card panel), API client, Vitest tests
  e2e/            Playwright end-to-end test
docker-compose.yml  db, api and web services for local development
```

## Database migrations

After changing `backend/app/models.py`:

```sh
cd backend
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

## License

GPL-3.0. See [LICENSE](LICENSE).
