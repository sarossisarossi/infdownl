"""safp_monthly_return: retornos por fuente de precio

Revision ID: d4a7b0e3f6c9
Revises: c3f6a9d2e5b8
Create Date: 2026-12-14 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'd4a7b0e3f6c9'
down_revision: Union[str, Sequence[str], None] = 'c3f6a9d2e5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('safp_monthly_return', sa.Column('fuente', sa.String(16), nullable=False, server_default='afp'))
    op.drop_constraint('safp_monthly_return_pkey', 'safp_monthly_return', type_='primary')
    op.create_primary_key('safp_monthly_return_pkey', 'safp_monthly_return', ['fuente', 'nemo', 'mes'])


def downgrade() -> None:
    # tabla derivada: las otras fuentes se vuelven a calcular
    op.execute("DELETE FROM safp_monthly_return WHERE fuente <> 'afp'")
    op.drop_constraint('safp_monthly_return_pkey', 'safp_monthly_return', type_='primary')
    op.create_primary_key('safp_monthly_return_pkey', 'safp_monthly_return', ['nemo', 'mes'])
    op.drop_column('safp_monthly_return', 'fuente')
