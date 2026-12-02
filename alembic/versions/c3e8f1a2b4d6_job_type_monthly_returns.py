"""job_type: monthly_returns

Revision ID: c3e8f1a2b4d6
Revises: b1d7e3f5a9c2
Create Date: 2026-11-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'c3e8f1a2b4d6'
down_revision: Union[str, Sequence[str], None] = 'b1d7e3f5a9c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'monthly_returns'")


def downgrade() -> None:
    # Postgres no permite quitar un valor de un enum; no se hace nada.
    pass
