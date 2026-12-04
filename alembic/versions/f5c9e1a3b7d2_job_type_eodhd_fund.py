"""job_type eodhd_fund (descarga de fundamentales desde la pestaña)

Revision ID: f5c9e1a3b7d2
Revises: e3a7c9d1f5b8
Create Date: 2026-12-03 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'f5c9e1a3b7d2'
down_revision: Union[str, Sequence[str], None] = 'e3a7c9d1f5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'eodhd_fund'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
