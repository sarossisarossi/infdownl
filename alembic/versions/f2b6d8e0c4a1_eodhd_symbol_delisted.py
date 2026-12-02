"""eodhd.symbol.delisted y eodhd.fetch_log.n_delisted

Revision ID: f2b6d8e0c4a1
Revises: e1a5c7d9b3f2
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f2b6d8e0c4a1'
down_revision: Union[str, Sequence[str], None] = 'e1a5c7d9b3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('symbol', sa.Column('delisted', sa.Boolean(), nullable=True), schema='eodhd')
    op.add_column('fetch_log', sa.Column('n_delisted', sa.Integer(), nullable=True), schema='eodhd')


def downgrade() -> None:
    op.drop_column('fetch_log', 'n_delisted', schema='eodhd')
    op.drop_column('symbol', 'delisted', schema='eodhd')
