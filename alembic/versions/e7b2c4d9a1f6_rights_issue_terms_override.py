"""rights_issue_terms_override table

Revision ID: e7b2c4d9a1f6
Revises: d6a1b9c3e4f5
Create Date: 2026-11-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e7b2c4d9a1f6'
down_revision: Union[str, Sequence[str], None] = 'd6a1b9c3e4f5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'rights_issue_terms_override',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('nemo', sa.String(length=64), nullable=False),
        sa.Column('fec_lim', sa.Date(), nullable=False),
        sa.Column('descrip_norm', sa.Text(), nullable=False),
        sa.Column('strike_price', sa.Float(), nullable=True),
        sa.Column('strike_currency', sa.String(length=8), nullable=True),
        sa.Column('ratio_new', sa.Float(), nullable=True),
        sa.Column('ratio_old', sa.Float(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nemo', 'fec_lim', 'descrip_norm', name='uq_rights_terms'),
    )


def downgrade() -> None:
    op.drop_table('rights_issue_terms_override')
