"""Macro fase 2: eventos de calendario (FOMC) y tareas automáticas macro

Revision ID: e6a2c4d8f0b5
Revises: d5f1b3c9e7a4
"""
import sqlalchemy as sa
from alembic import op

revision = "e6a2c4d8f0b5"
down_revision = "d5f1b3c9e7a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calendar_event",
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("start_date", sa.Date),
        sa.Column("note", sa.String(256)),
        sa.Column("source_url", sa.String(256)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        schema="macro",
    )
    # hora de Chile: después de las descargas de EODHD de las 05:45
    op.execute("""INSERT INTO automation_task (id, enabled, hour, minute, days, params) VALUES
        ('macro', true, 6, 30, '*', '{}'::json),
        ('macro_calendar', true, 6, 50, 'mon', '{}'::json)
        ON CONFLICT (id) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM automation_task WHERE id IN ('macro', 'macro_calendar')")
    op.drop_table("calendar_event", schema="macro")
