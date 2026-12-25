"""fotos de cadenas de opciones y job_type options_snapshot

Revision ID: f1b7d5e9a3c6
Revises: e0a6c4d8f2b5
"""
import sqlalchemy as sa
from alembic import op

revision = "f1b7d5e9a3c6"
down_revision = "e0a6c4d8f2b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'options_snapshot'")
    op.create_table(
        "option_snapshot",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("trade_date", sa.Date, nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("underlying_price", sa.Float),
        sa.Column("n_contracts", sa.Integer, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("trade_date", "symbol", "source", name="uq_option_snapshot"),
    )
    op.create_table(
        "option_quote",
        sa.Column("snapshot_id", sa.Integer, sa.ForeignKey("option_snapshot.id"), primary_key=True),
        sa.Column("contract", sa.String(32), primary_key=True),
        sa.Column("expiration", sa.Date, nullable=False),
        sa.Column("type", sa.String(1), nullable=False),
        sa.Column("strike", sa.Float, nullable=False),
        *[sa.Column(c, sa.Float) for c in ("open", "high", "low", "last", "bid", "ask", "iv")],
        sa.Column("volume", sa.BigInteger),
        sa.Column("open_interest", sa.BigInteger),
        sa.Column("last_trade_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_option_quote_exp", "option_quote", ["snapshot_id", "expiration"])


def downgrade() -> None:
    op.drop_table("option_quote")
    op.drop_table("option_snapshot")
