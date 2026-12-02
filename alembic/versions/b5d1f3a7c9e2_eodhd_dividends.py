"""eodhd.dividend, eodhd.div_download y job_type eodhd_div

Revision ID: b5d1f3a7c9e2
Revises: a3c9e5f1d7b2
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b5d1f3a7c9e2'
down_revision: Union[str, Sequence[str], None] = 'a3c9e5f1d7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'eodhd_div'")
    op.create_table(
        'dividend',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('value', sa.Float(), nullable=True),
        sa.Column('unadjusted_value', sa.Float(), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('declaration_date', sa.Date(), nullable=True),
        sa.Column('record_date', sa.Date(), nullable=True),
        sa.Column('payment_date', sa.Date(), nullable=True),
        sa.Column('period', sa.String(length=32), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'date', 'seq'),
        schema='eodhd',
    )
    op.create_table(
        'div_download',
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
    op.drop_table('div_download', schema='eodhd')
    op.drop_table('dividend', schema='eodhd')
    # el valor 'eodhd_div' del enum job_type queda (Postgres no permite quitarlo)
