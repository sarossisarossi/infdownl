"""Macro fase 5: miembros históricos del S&P 500 (EODHD GSPC.INDX)

Revision ID: b9c5d7e1f3a8
Revises: a8b4c6d0e2f7
"""
import sqlalchemy as sa
from alembic import op

revision = "b9c5d7e1f3a8"
down_revision = "a8b4c6d0e2f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "index_member",
        sa.Column("index_code", sa.String(16), primary_key=True),
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("period", sa.Integer, primary_key=True),  # 1, 2…: una empresa puede salir y volver a entrar
        sa.Column("name", sa.String(256)),
        sa.Column("start_date", sa.Date),
        sa.Column("end_date", sa.Date),
        sa.Column("is_active_now", sa.Integer),
        sa.Column("is_delisted", sa.Integer),
        sa.Column("sector", sa.String(64)),
        sa.Column("weight", sa.Float),
        sa.Column("raw", sa.JSON, nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        schema="macro",
    )


def downgrade() -> None:
    op.drop_table("index_member", schema="macro")
