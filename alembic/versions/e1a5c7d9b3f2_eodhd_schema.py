"""eodhd schema: exchange, symbol, fetch_log

Revision ID: e1a5c7d9b3f2
Revises: d4f9a2b6c8e1
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e1a5c7d9b3f2'
down_revision: Union[str, Sequence[str], None] = 'd4f9a2b6c8e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.execute('CREATE SCHEMA IF NOT EXISTS eodhd')
    op.create_table(
        'exchange',
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.Text(), nullable=True),
        sa.Column('operating_mic', sa.Text(), nullable=True),
        sa.Column('country', sa.String(length=128), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('country_iso2', sa.String(length=8), nullable=True),
        sa.Column('country_iso3', sa.String(length=8), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('code'),
        schema='eodhd',
    )
    op.create_table(
        'symbol',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.Text(), nullable=True),
        sa.Column('country', sa.String(length=128), nullable=True),
        sa.Column('exchange', sa.String(length=64), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('type', sa.String(length=64), nullable=True),
        sa.Column('isin', sa.String(length=32), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('exchange_code', 'code', name='uq_eodhd_symbol'),
        schema='eodhd',
    )
    op.create_index('ix_eodhd_symbol_exchange_code', 'symbol', ['exchange_code'], schema='eodhd')
    op.create_table(
        'fetch_log',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('exchange_code', sa.String(length=32), nullable=True),
        sa.Column('fetched_at', TS, nullable=False),
        sa.Column('n_total', sa.Integer(), nullable=False),
        sa.Column('n_new', sa.Integer(), nullable=False),
        sa.Column('n_updated', sa.Integer(), nullable=False),
        sa.Column('n_removed', sa.Integer(), nullable=False),
        sa.Column('n_reappeared', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        schema='eodhd',
    )


def downgrade() -> None:
    op.drop_table('fetch_log', schema='eodhd')
    op.drop_index('ix_eodhd_symbol_exchange_code', table_name='symbol', schema='eodhd')
    op.drop_table('symbol', schema='eodhd')
    op.drop_table('exchange', schema='eodhd')
    op.execute('DROP SCHEMA IF EXISTS eodhd')
