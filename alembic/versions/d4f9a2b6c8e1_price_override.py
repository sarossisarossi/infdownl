"""price_override table

Revision ID: d4f9a2b6c8e1
Revises: c3e8f1a2b4d6
Create Date: 2026-11-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4f9a2b6c8e1'
down_revision: Union[str, Sequence[str], None] = 'c3e8f1a2b4d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'price_override',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('tipo', sa.String(length=10), nullable=False),
        sa.Column('nemo', sa.String(length=64), nullable=False),
        sa.Column('fecha', sa.Date(), nullable=False),
        sa.Column('action', sa.String(length=10), nullable=False),
        sa.Column('precio', sa.Float(), nullable=True),
        sa.Column('precio_original', sa.Float(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tipo', 'nemo', 'fecha', name='uq_price_override'),
    )


def downgrade() -> None:
    op.drop_table('price_override')
