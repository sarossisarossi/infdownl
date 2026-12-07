"""job_type afp_consolidate (pestaña AFP → Consolidar)

Revision ID: a1f4c7e2d9b6
Revises: f5c9e1a3b7d2
Create Date: 2026-12-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'a1f4c7e2d9b6'
down_revision: Union[str, Sequence[str], None] = 'f5c9e1a3b7d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'afp_consolidate'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
