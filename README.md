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
```

CI (`.github/workflows/ci.yml`) runs all of these on every pull request, checks that the
migrations match the models (`alembic check`), and starts the whole stack with
`docker compose up --wait` to confirm it comes up.

## Layout

```
backend/
  app/            FastAPI app, settings, database session, models, response schemas
  alembic/        Migrations: 0001 creates the schema, 0002 seeds the board
  tests/          pytest suite (runs against real PostgreSQL)
frontend/
  src/            React app (board grid), API types, Vitest tests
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
