"""job_type analisis_monto (pestaña Análisis › Monto transado: cálculo por bolsa)

Revision ID: c3f6a9d2e5b8
Revises: b2e5d8f1a4c7
Create Date: 2026-12-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'c3f6a9d2e5b8'
down_revision: Union[str, Sequence[str], None] = 'b2e5d8f1a4c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'analisis_monto'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
