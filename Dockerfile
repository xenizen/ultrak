# Production image: the API serves the built web app and the MCP server, so one container
# (plus PostgreSQL) runs the whole board. Local development uses docker-compose.yml instead.
#
#   docker build -t ultrak .
#   docker run -p 8000:8000 -e DATABASE_URL=... -e BOARD_PASSWORD=... -e SECRET_KEY=... ultrak

FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STATIC_DIR=/app/static \
    PORT=8000

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY backend/ ./
COPY --from=web /web/dist ./static

RUN useradd --create-home ultrak
USER ultrak

EXPOSE 8000

# Apply migrations (which also seed the board), then serve. --proxy-headers trusts the
# host's load balancer for the client address (used to limit wrong-password attempts).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
