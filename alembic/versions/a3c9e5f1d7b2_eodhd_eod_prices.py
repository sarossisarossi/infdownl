"""eodhd.eod_price, eodhd.eod_download y job_type eodhd_eod

Revision ID: a3c9e5f1d7b2
Revises: f2b6d8e0c4a1
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3c9e5f1d7b2'
down_revision: Union[str, Sequence[str], None] = 'f2b6d8e0c4a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'eodhd_eod'")
    op.create_table(
        'eod_price',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('open', sa.Float(), nullable=True),
        sa.Column('high', sa.Float(), nullable=True),
        sa.Column('low', sa.Float(), nullable=True),
        sa.Column('close', sa.Float(), nullable=True),
        sa.Column('adjusted_close', sa.Float(), nullable=True),
        sa.Column('volume', sa.Float(), nullable=True),
        sa.Column('fetched_at', TS, nullable=False),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'date'),
        schema='eodhd',
    )
    op.create_table(
        'eod_download',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('fetched_at', TS, nullable=False),
        sa.Column('ok_at', TS, nullable=True),
        sa.Column('n_rows', sa.Integer(), nullable=False),
        sa.Column('first_date', sa.Date(), nullable=True),
        sa.Column('last_date', sa.Date(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('job_id', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code'),
        schema='eodhd',
    )


def downgrade() -> None:
    op.drop_table('eod_download', schema='eodhd')
    op.drop_table('eod_price', schema='eodhd')
    # el valor 'eodhd_eod' del enum job_type queda (Postgres no permite quitarlo)
