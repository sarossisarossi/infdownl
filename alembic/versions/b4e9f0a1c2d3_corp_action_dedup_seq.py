"""corporate actions: dedup_seq for same-day identical descriptions

Revision ID: b4e9f0a1c2d3
Revises: a7d3c1e2f9b0
Create Date: 2026-11-09 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b4e9f0a1c2d3'
down_revision: Union[str, Sequence[str], None] = 'a7d3c1e2f9b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'corporate_actions_review',
        sa.Column('dedup_seq', sa.Integer(), nullable=False, server_default='0'),
    )
    op.drop_constraint('uq_corp_action_natural_key', 'corporate_actions_review', type_='unique')
    op.create_unique_constraint(
        'uq_corp_action_natural_key', 'corporate_actions_review',
        ['stock_id', 'fec_lim', 'descrip_vc', 'dedup_seq'],
    )


def downgrade() -> None:
    op.drop_constraint('uq_corp_action_natural_key', 'corporate_actions_review', type_='unique')
    op.create_unique_constraint(
        'uq_corp_action_natural_key', 'corporate_actions_review',
        ['stock_id', 'fec_lim', 'descrip_vc'],
    )
    op.drop_column('corporate_actions_review', 'dedup_seq')
