"""row_classification_override table

Revision ID: d6a1b9c3e4f5
Revises: c5f2a8d1e7b4
Create Date: 2026-11-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd6a1b9c3e4f5'
down_revision: Union[str, Sequence[str], None] = 'c5f2a8d1e7b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'row_classification_override',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('target_table', sa.String(length=40), nullable=False),
        sa.Column('nemo', sa.String(length=64), nullable=False),
        sa.Column('descrip_norm', sa.Text(), nullable=False),
        sa.Column('fec_lim', sa.Date(), nullable=False),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('target_table', 'nemo', 'descrip_norm', 'fec_lim', name='uq_row_override'),
    )


def downgrade() -> None:
    op.drop_table('row_classification_override')
