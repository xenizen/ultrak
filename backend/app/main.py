import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import cards, rules
from app.config import get_settings
from app.db import SessionLocal, get_session
from app.errors import ApiError, install_error_handlers
from app.models import DEFAULT_BOARD_ID, Board, BoardColumn, Card, Comment, Lane
from app.schemas import BoardOut, CardSummary, ColumnOut, ErrorOut

logger = logging.getLogger("app.overdue")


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
    minutes = get_settings().overdue_check_minutes
    task = asyncio.create_task(overdue_loop(minutes * 60)) if minutes > 0 else None
    yield
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="UltraK API",
    version="0.3.0",
    lifespan=lifespan,
    description=(
        "A single-board kanban API. Errors return a stable `code` and a plain `message`. "
        "Say who is acting with the `X-UltraK-Source` (web, api or claude) and "
        "`X-UltraK-Actor` headers."
    ),
)
install_error_handlers(app)
app.include_router(cards.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
