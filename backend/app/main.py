from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.models import DEFAULT_BOARD_ID, Board, BoardColumn, Card, Lane
from app.schemas import BoardOut, CardSummary, ColumnOut

app = FastAPI(title="UltraK API", version="0.1.0")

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


@app.get("/api/board", response_model=BoardOut)
def get_board(session: SessionDep) -> BoardOut:
    """The board with its cards, grouped by column and lane.

    Phase 1 serves the seeded board read-only; card editing and moves come in Phase 2.
    """
    board = session.get(Board, DEFAULT_BOARD_ID)
    if board is None:
        raise HTTPException(status_code=404, detail="Board not found. Run the migrations.")
    cards = session.scalars(
        select(Card).where(Card.board_id == board.id).order_by(Card.position)
    ).all()
    cells = {col: {lane: [] for lane in Lane} for col in BoardColumn}
    for card in cards:
        cells[card.column][card.lane].append(CardSummary.model_validate(card))
    return BoardOut(
        id=board.id,
        name=board.name,
        columns=[
            ColumnOut(column=col, lanes={lane: cells[col][lane] for lane in Lane})
            for col in BoardColumn
        ],
    )
