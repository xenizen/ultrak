import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.routing import Route

from app import auth, cards, rules, views
from app.auth import require_access
from app.base_path import BasePathMiddleware
from app.config import get_settings
from app.db import SessionLocal, get_session
from app.errors import ApiError, install_error_handlers
from app.mcp_server import McpGate, build_mcp
from app.models import DEFAULT_BOARD_ID, Board, BoardColumn, Card, Comment, Lane
from app.no_store import NoStoreMiddleware
from app.schemas import BoardOut, CardSummary, ColumnOut, ErrorOut

logger = logging.getLogger("app.overdue")
startup_logger = logging.getLogger("app.startup")


def check_overdue_once() -> list[str]:
    with SessionLocal() as session:
        return rules.run_overdue_check(session)


async def overdue_loop(interval_seconds: float) -> None:
    """Move overdue cards into Risk every interval, even when nobody has the board open."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await asyncio.to_thread(check_overdue_once)
        except Exception:
            logger.exception("Overdue check failed; trying again next interval")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if not settings.auth_on:
        startup_logger.warning("AUTH=off: anyone who can reach this server can change the board.")
    elif not settings.board_password:
        startup_logger.warning("BOARD_PASSWORD is not set, so nobody can sign in to the web app.")
    if settings.auth_on and not settings.secret_key:
        startup_logger.warning("SECRET_KEY is not set; restarting signs everyone out.")
    minutes = settings.overdue_check_minutes
    task = asyncio.create_task(overdue_loop(minutes * 60)) if minutes > 0 else None
    async with mcp_gate.running():
        yield
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="UltraK API",
    version="0.4.0",
    lifespan=lifespan,
    description=(
        "A single-board kanban API. Errors return a stable `code` and a plain `message`. "
        "Authenticate with `Authorization: Bearer <API token>` (scopes: read, write, "
        "delete). Say who is acting with the `X-UltraK-Source` (web, api or claude) and "
        "`X-UltraK-Actor` headers; a token's own source always wins. Claude can also use "
        "the MCP server at `/mcp` with the same token."
    ),
)
install_error_handlers(app)
app.include_router(auth.router)
app.include_router(auth.tokens_router)
app.include_router(views.router)
app.include_router(cards.router)

mcp_gate = McpGate(build_mcp(app))
app.router.routes.append(Route("/mcp", endpoint=mcp_gate, methods=["GET", "POST", "DELETE"]))

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(NoStoreMiddleware)
# Outermost, so every route (API, /mcp, the web app) sees paths without the sub-path.
app.add_middleware(BasePathMiddleware)

SessionDep = Annotated[Session, Depends(get_session)]


@app.get("/api/health")
def health(session: SessionDep, response: Response) -> dict[str, str]:
    """Liveness check for hosting. Reports whether the database answers."""
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "unreachable"}
    return {"status": "ok", "database": "ok"}


@app.get(
    "/api/board",
    response_model=BoardOut,
    dependencies=[Depends(require_access)],
    responses={404: {"model": ErrorOut, "description": "board_not_found"}},
)
def get_board(session: SessionDep) -> BoardOut:
    """The board with its cards, grouped by column and lane, top of each cell first.

    Runs the overdue check first, so a late card is never shown On Track.
    """
    rules.run_overdue_check(session)
    board = session.get(Board, DEFAULT_BOARD_ID)
    if board is None:
        raise ApiError(404, "board_not_found", "The board does not exist. Run the migrations.")
    counts = dict(
        session.execute(
            select(Comment.card_id, func.count())
            .join(Card, Card.id == Comment.card_id)
            .where(Card.board_id == board.id)
            .group_by(Comment.card_id)
        ).all()
    )
    board_cards = session.scalars(
        select(Card).where(Card.board_id == board.id).order_by(Card.position, Card.number)
    ).all()
    cells: dict[BoardColumn, dict[Lane, list[CardSummary]]] = {
        col: {lane: [] for lane in Lane} for col in BoardColumn
    }
    for card in board_cards:
        summary = CardSummary.model_validate(card)
        summary.comment_count = counts.get(card.id, 0)
        cells[card.column][card.lane].append(summary)
    return BoardOut(
        id=board.id,
        name=board.name,
        columns=[
            ColumnOut(column=col, lanes={lane: cells[col][lane] for lane in Lane})
            for col in BoardColumn
        ],
    )


# The built web app, when present (the production image puts it in /app/static). Mounted
# last so every /api route and /mcp win.
_static = Path(get_settings().static_dir) if get_settings().static_dir else None
if _static is not None and _static.is_dir():
    app.mount("/", StaticFiles(directory=_static, html=True), name="web")
