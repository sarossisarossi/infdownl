"""nemo_alias table

Revision ID: a9c4e1b7d2f3
Revises: f8c3d5e0b2a7
Create Date: 2026-11-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9c4e1b7d2f3'
down_revision: Union[str, Sequence[str], None] = 'f8c3d5e0b2a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'nemo_alias',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('old_nemo', sa.String(length=64), nullable=False),
        sa.Column('new_nemo', sa.String(length=64), nullable=False),
        sa.Column('last_date', sa.Date(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('old_nemo', 'new_nemo', name='uq_nemo_alias'),
    )


def downgrade() -> None:
    op.drop_table('nemo_alias')
