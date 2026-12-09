"""job_type afp_agregada (pestaña AFP → ConsolidaAfp: descarga de la cartera agregada)

Revision ID: b2e5d8f1a4c7
Revises: a1f4c7e2d9b6
Create Date: 2026-12-07 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'b2e5d8f1a4c7'
down_revision: Union[str, Sequence[str], None] = 'a1f4c7e2d9b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'afp_agregada'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
