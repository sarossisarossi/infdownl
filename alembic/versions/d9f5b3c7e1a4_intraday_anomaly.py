"""eodhd.intraday_anomaly: saltos sospechosos detectados en las velas intradía

Revision ID: d9f5b3c7e1a4
Revises: c8e4a2b6d0f3
"""
from alembic import op
import sqlalchemy as sa

revision = "d9f5b3c7e1a4"
down_revision = "c8e4a2b6d0f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intraday_anomaly",
        sa.Column("exchange_code", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("interval", sa.String(length=4), nullable=False),
        sa.Column("ts", sa.BigInteger(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("session", sa.String(length=8), nullable=False),
        sa.Column("ret", sa.Float(), nullable=False),
        sa.Column("price_prev", sa.Float(), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("eod_close", sa.Float(), nullable=True),
        sa.Column("volume", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="nuevo"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("exchange_code", "code", "interval", "ts"),
        schema="eodhd",
    )
    for c in ("day", "kind", "status"):
        op.create_index(f"ix_eodhd_intraday_anomaly_{c}", "intraday_anomaly", [c], schema="eodhd")


def downgrade() -> None:
    op.drop_table("intraday_anomaly", schema="eodhd")
