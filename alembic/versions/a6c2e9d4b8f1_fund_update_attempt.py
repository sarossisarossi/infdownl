"""eodhd.fund_update_attempt: intentos de conseguir el trimestre nuevo de una empresa

Revision ID: a6c2e9d4b8f1
Revises: e5b8c1f4a7d0
"""
from alembic import op
import sqlalchemy as sa

revision = "a6c2e9d4b8f1"
down_revision = "e5b8c1f4a7d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fund_update_attempt",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("target_period", sa.Date(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("got", sa.Boolean(), nullable=False),
        sa.Column("job_id", sa.String(length=64), nullable=True),
        schema="eodhd",
    )
    op.create_index("ix_eodhd_fund_update_attempt_key", "fund_update_attempt",
                    ["exchange_code", "code", "target_period"], schema="eodhd")


def downgrade() -> None:
    op.drop_index("ix_eodhd_fund_update_attempt_key", table_name="fund_update_attempt", schema="eodhd")
    op.drop_table("fund_update_attempt", schema="eodhd")
