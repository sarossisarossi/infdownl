"""dividend_source_empty table

Revision ID: a7d3c1e2f9b0
Revises: 741f3212e2a9
Create Date: 2026-11-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d3c1e2f9b0'
down_revision: Union[str, Sequence[str], None] = '741f3212e2a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'dividend_source_empty',
        sa.Column('nemo', sa.String(length=64), nullable=False),
        sa.Column('source_file', sa.String(length=255), nullable=False),
        sa.Column('page_url', sa.Text(), nullable=True),
        sa.Column('request_url', sa.Text(), nullable=True),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reason', sa.String(length=64), nullable=False),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('nemo'),
    )


def downgrade() -> None:
    op.drop_table('dividend_source_empty')
