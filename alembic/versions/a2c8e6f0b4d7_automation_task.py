"""configuración de las descargas automáticas y job_type automation

Revision ID: a2c8e6f0b4d7
Revises: f1b7d5e9a3c6
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "a2c8e6f0b4d7"
down_revision = "f1b7d5e9a3c6"
branch_labels = None
depends_on = None

SEED = [
    ("bulk", "*", {"exchanges": ["US", "SN"], "kinds": ["eod", "dividends", "splits"], "sessions": 5}),
    ("mercado", "*", {}),
    ("fund_updates", "thu", {"days": 7, "situations": ["por_bajar", "falta"]}),
]


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'automation'")
    t = op.create_table(
        "automation_task",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("hour", sa.Integer, nullable=False),
        sa.Column("minute", sa.Integer, nullable=False),
        sa.Column("days", sa.String(32), nullable=False),
        sa.Column("params", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.bulk_insert(t, [{"id": i, "enabled": True, "hour": 5, "minute": 45, "days": d, "params": p} for i, d, p in SEED])


def downgrade() -> None:
    op.drop_table("automation_task")
