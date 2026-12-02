"""safp_monthly_return table

Revision ID: b1d7e3f5a9c2
Revises: a9c4e1b7d2f3
Create Date: 2026-11-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b1d7e3f5a9c2'
down_revision: Union[str, Sequence[str], None] = 'a9c4e1b7d2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'safp_monthly_return',
        sa.Column('nemo', sa.String(length=64), nullable=False),
        sa.Column('mes', sa.Date(), nullable=False),
        sa.Column('retorno_total', sa.Float(), nullable=False),
        sa.Column('fecha_ini', sa.Date(), nullable=False),
        sa.Column('fecha_fin', sa.Date(), nullable=False),
        sa.Column('precio_ini', sa.Float(), nullable=False),
        sa.Column('precio_fin', sa.Float(), nullable=False),
        sa.Column('n_dias', sa.Integer(), nullable=False),
        sa.Column('n_cambios', sa.Integer(), nullable=False),
        sa.Column('origen', sa.String(length=64), nullable=True),
        sa.Column('computed_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('nemo', 'mes'),
    )
    op.create_index('ix_safp_monthly_return_mes', 'safp_monthly_return', ['mes'])


def downgrade() -> None:
    op.drop_index('ix_safp_monthly_return_mes', table_name='safp_monthly_return')
    op.drop_table('safp_monthly_return')
