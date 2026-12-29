"""Macro fase 5: calendario económico de EODHD (dato, consenso y anterior) con historial de versiones

Revision ID: a8b4c6d0e2f7
Revises: f7a3d5b9c1e6
"""
import sqlalchemy as sa
from alembic import op

revision = "a8b4c6d0e2f7"
down_revision = "f7a3d5b9c1e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "economic_event",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("type", sa.String(160), nullable=False),
        sa.Column("comparison", sa.String(16)),
        sa.Column("period", sa.String(32)),
        sa.Column("country", sa.String(8), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actual", sa.Float),
        sa.Column("previous", sa.Float),
        sa.Column("estimate", sa.Float),
        sa.Column("previous_revised_from", sa.Float),
        sa.Column("importance", sa.String(12)),
        sa.Column("unit", sa.String(16)),
        sa.Column("scale", sa.String(8)),
        sa.Column("status", sa.String(16)),
        sa.Column("category", sa.String(16)),
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        schema="macro",
    )
    op.create_index("ix_economic_event_type_at", "economic_event", ["type", "event_at"], schema="macro")
    op.create_index("ix_economic_event_at", "economic_event", ["event_at"], schema="macro")
    op.create_table(
        "economic_event_version",
        sa.Column("event_id", sa.String(32), sa.ForeignKey("macro.economic_event.id"), primary_key=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actual", sa.Float),
        sa.Column("previous", sa.Float),
        sa.Column("estimate", sa.Float),
        schema="macro",
    )


def downgrade() -> None:
    op.drop_table("economic_event_version", schema="macro")
    op.drop_index("ix_economic_event_at", table_name="economic_event", schema="macro")
    op.drop_index("ix_economic_event_type_at", table_name="economic_event", schema="macro")
    op.drop_table("economic_event", schema="macro")
