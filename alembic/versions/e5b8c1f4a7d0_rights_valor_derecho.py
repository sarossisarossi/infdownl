"""valor del derecho de una emisión de pago anotado a mano

Revision ID: e5b8c1f4a7d0
Revises: d4a7b0e3f6c9
"""
from alembic import op
import sqlalchemy as sa

revision = "e5b8c1f4a7d0"
down_revision = "d4a7b0e3f6c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rights_issue_terms_override", sa.Column("valor_derecho", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("rights_issue_terms_override", "valor_derecho")
