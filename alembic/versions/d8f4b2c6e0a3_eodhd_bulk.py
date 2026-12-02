"""eodhd.split, eodhd.bulk_download y job_type eodhd_bulk

Revision ID: d8f4b2c6e0a3
Revises: c7e3a9b1d5f4
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd8f4b2c6e0a3'
down_revision: Union[str, Sequence[str], None] = 'c7e3a9b1d5f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'eodhd_bulk'")
    op.create_table(
        'split',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('split', sa.String(length=64), nullable=True),
        sa.Column('ratio_new', sa.Float(), nullable=True),
        sa.Column('ratio_old', sa.Float(), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'date'),
        schema='eodhd',
    )
    op.create_table(
        'bulk_download',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('fetched_at', TS, nullable=False),
        sa.Column('ok_at', TS, nullable=True),
        sa.Column('n_rows', sa.Integer(), nullable=False),
        sa.Column('n_new', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('job_id', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'kind', 'date'),
        schema='eodhd',
    )


def downgrade() -> None:
    op.drop_table('bulk_download', schema='eodhd')
    op.drop_table('split', schema='eodhd')
    # el valor 'eodhd_bulk' del enum job_type queda (Postgres no permite quitarlo)
