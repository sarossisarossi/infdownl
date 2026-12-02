"""job_type: safp_download

Revision ID: f8c3d5e0b2a7
Revises: e7b2c4d9a1f6
Create Date: 2026-11-20 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'f8c3d5e0b2a7'
down_revision: Union[str, Sequence[str], None] = 'e7b2c4d9a1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'safp_download'")


def downgrade() -> None:
    # Postgres no permite quitar un valor de un enum; no se hace nada.
    pass
