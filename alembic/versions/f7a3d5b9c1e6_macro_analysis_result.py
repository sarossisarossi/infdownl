"""Macro fase 3: resultados de análisis (validación del puntaje de recesión)

Revision ID: f7a3d5b9c1e6
Revises: e6a2c4d8f0b5
"""
import sqlalchemy as sa
from alembic import op

revision = "f7a3d5b9c1e6"
down_revision = "e6a2c4d8f0b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysis_result",
        sa.Column("code", sa.String(48), primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
        schema="macro",
    )


def downgrade() -> None:
    op.drop_table("analysis_result", schema="macro")
