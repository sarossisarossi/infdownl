"""eodhd.intraday_window: ventanas de velas intradía ya pedidas

Revision ID: b7d3f1a5c9e2
Revises: a6c2e9d4b8f1
"""
from alembic import op
import sqlalchemy as sa

revision = "b7d3f1a5c9e2"
down_revision = "a6c2e9d4b8f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intraday_window",
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("interval", sa.String(length=4), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("req_to", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("n_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("exchange_code", "code", "interval", "from_date"),
        schema="eodhd",
    )
    op.create_index("ix_eodhd_intraday_window_status", "intraday_window", ["status"], schema="eodhd")


def downgrade() -> None:
    op.drop_index("ix_eodhd_intraday_window_status", table_name="intraday_window", schema="eodhd")
    op.drop_table("intraday_window", schema="eodhd")
