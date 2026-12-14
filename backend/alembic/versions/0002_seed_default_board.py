"""seed the default board

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-14

v1 has a single board. It gets a fixed id so the API can find it without a lookup,
and so multi-board support in Phase 5 needs no migration of existing cards.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_BOARD_ID = "00000000-0000-4000-8000-000000000001"


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO boards (id, name) VALUES (CAST(:id AS uuid), :name) "
            "ON CONFLICT (id) DO NOTHING"
        ).bindparams(id=DEFAULT_BOARD_ID, name="UltraK")
    )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM boards WHERE id = CAST(:id AS uuid)").bindparams(id=DEFAULT_BOARD_ID)
    )
