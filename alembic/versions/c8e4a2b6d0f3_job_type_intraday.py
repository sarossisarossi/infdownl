"""job_type intraday (descarga de velas intradía)

Revision ID: c8e4a2b6d0f3
Revises: b7d3f1a5c9e2
"""
from alembic import op

revision = "c8e4a2b6d0f3"
down_revision = "b7d3f1a5c9e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'intraday'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
