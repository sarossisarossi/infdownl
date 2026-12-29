"""sondeo intradía de opciones (option_probe)

Revision ID: b3d9f1a7c5e2
Revises: a2c8e6f0b4d7
"""
import sqlalchemy as sa
from alembic import op

revision = "b3d9f1a7c5e2"
down_revision = "a2c8e6f0b4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "option_probe",
        sa.Column("captured_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("expiration", sa.Date, primary_key=True),
        sa.Column("underlying_price", sa.Float),
        sa.Column("n_contracts", sa.Integer, nullable=False),
        *[sa.Column(c, sa.BigInteger, nullable=False) for c in ("oi_calls", "oi_puts", "vol_calls", "vol_puts")],
        sa.Column("oi_hash", sa.String(16), nullable=False),
    )
    op.create_index("ix_option_probe_sym", "option_probe", ["symbol", "captured_at"])


def downgrade() -> None:
    op.drop_table("option_probe")
