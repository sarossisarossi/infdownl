"""cadenas completas intradía de opciones (30 días rodantes)

Revision ID: c4e0a2b8d6f3
Revises: b3d9f1a7c5e2
"""
import sqlalchemy as sa
from alembic import op

revision = "c4e0a2b8d6f3"
down_revision = "b3d9f1a7c5e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "option_intraday_snapshot",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("underlying_price", sa.Float),
        sa.Column("n_contracts", sa.Integer, nullable=False),
        sa.UniqueConstraint("symbol", "captured_at", name="uq_option_intraday_snapshot"),
    )
    op.create_index("ix_option_intraday_snapshot_captured_at", "option_intraday_snapshot", ["captured_at"])
    op.create_table(
        "option_intraday_quote",
        sa.Column("snapshot_id", sa.Integer, sa.ForeignKey("option_intraday_snapshot.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("expiration", sa.Date, primary_key=True),
        sa.Column("type", sa.String(1), primary_key=True),
        sa.Column("strike", sa.Float, primary_key=True),
        *[sa.Column(c, sa.Float) for c in ("bid", "ask", "last", "iv")],
        sa.Column("volume", sa.BigInteger),
        sa.Column("open_interest", sa.BigInteger),
        sa.Column("last_trade_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("option_intraday_quote")
    op.drop_table("option_intraday_snapshot")
