"""job_type intraday_quality (detección de saltos en velas intradía)

Revision ID: e0a6c4d8f2b5
Revises: d9f5b3c7e1a4
"""
from alembic import op

revision = "e0a6c4d8f2b5"
down_revision = "d9f5b3c7e1a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'intraday_quality'")


def downgrade() -> None:
    pass  # Postgres no permite quitar un valor de un enum
