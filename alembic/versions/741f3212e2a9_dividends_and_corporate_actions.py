"""dividends and corporate actions

Revision ID: 741f3212e2a9
Revises: 997df3e0e09f
Create Date: 2026-07-10 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '741f3212e2a9'
down_revision: Union[str, Sequence[str], None] = '997df3e0e09f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # lookup tables + seed data
    op.create_table(
        'dividend_type',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=30), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    op.create_table(
        'corporate_action_type',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=30), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code'),
    )
    dividend_type_t = sa.table('dividend_type', sa.column('code', sa.String))
    op.bulk_insert(dividend_type_t, [
        {"code": c} for c in
        ["provisorio", "definitivo", "adicional", "eventual", "optativo", "generico", "reparto_capital"]
    ])
    corporate_action_type_t = sa.table('corporate_action_type', sa.column('code', sa.String))
    op.bulk_insert(corporate_action_type_t, [
        {"code": c} for c in
        ["rights_issue", "bonus_issue", "merger", "spinoff", "forward_split",
         "exchange_other", "stock_dividend_inkind", "reverse_split", "manual_review"]
    ])

    # dividends
    op.create_table(
        'dividends',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('stock_id', sa.Integer(), nullable=False),
        sa.Column('tipo_id', sa.Integer(), nullable=False),
        sa.Column('descrip_vc', sa.Text(), nullable=False),
        sa.Column('fec_lim', sa.Date(), nullable=False),
        sa.Column('fec_pago', sa.Date(), nullable=True),
        sa.Column('declared_currency', sa.String(length=8), nullable=True),
        sa.Column('declared_amount', sa.Float(), nullable=True),
        sa.Column('paid_amount', sa.Float(), nullable=True),
        sa.Column('fx_pending', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('num_acc_ant', sa.BigInteger(), nullable=False),
        sa.Column('num_acc_der', sa.BigInteger(), nullable=False),
        sa.Column('num_acc_nue', sa.BigInteger(), nullable=False),
        sa.Column('pre_ant_vc', sa.Float(), nullable=False),
        sa.Column('pre_ex_vc', sa.Float(), nullable=False),
        sa.Column('dedup_seq', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('source_file', sa.String(length=255), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('classification_source', sa.String(length=10), nullable=False, server_default='auto'),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['stock_id'], ['stocks.id']),
        sa.ForeignKeyConstraint(['tipo_id'], ['dividend_type.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stock_id', 'fec_lim', 'descrip_vc', 'dedup_seq', name='uq_dividend_natural_key'),
    )

    # corporate_actions_review
    op.create_table(
        'corporate_actions_review',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('stock_id', sa.Integer(), nullable=False),
        sa.Column('action_type_id', sa.Integer(), nullable=False),
        sa.Column('descrip_vc', sa.Text(), nullable=False),
        sa.Column('fec_lim', sa.Date(), nullable=False),
        sa.Column('fec_pago', sa.Date(), nullable=True),
        sa.Column('ratio_new', sa.Float(), nullable=True),
        sa.Column('ratio_old', sa.Float(), nullable=True),
        sa.Column('counterparty_nemo', sa.String(length=255), nullable=True),
        sa.Column('num_acc_ant', sa.BigInteger(), nullable=False),
        sa.Column('num_acc_der', sa.BigInteger(), nullable=False),
        sa.Column('num_acc_nue', sa.BigInteger(), nullable=False),
        sa.Column('source_file', sa.String(length=255), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('classification_source', sa.String(length=10), nullable=False, server_default='auto'),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['stock_id'], ['stocks.id']),
        sa.ForeignKeyConstraint(['action_type_id'], ['corporate_action_type.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stock_id', 'fec_lim', 'descrip_vc', name='uq_corp_action_natural_key'),
    )

    # override tables (manual reclassification, keyed by normalized description)
    op.create_table(
        'dividend_override',
        sa.Column('descrip_norm', sa.Text(), nullable=False),
        sa.Column('tipo_code', sa.String(length=30), nullable=False),
        sa.Column('declared_currency', sa.String(length=8), nullable=True),
        sa.Column('declared_amount', sa.Float(), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tipo_code'], ['dividend_type.code']),
        sa.PrimaryKeyConstraint('descrip_norm'),
    )
    op.create_table(
        'corporate_action_override',
        sa.Column('descrip_norm', sa.Text(), nullable=False),
        sa.Column('action_type_code', sa.String(length=30), nullable=False),
        sa.Column('ratio_new', sa.Float(), nullable=True),
        sa.Column('ratio_old', sa.Float(), nullable=True),
        sa.Column('counterparty_nemo', sa.String(length=255), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['action_type_code'], ['corporate_action_type.code']),
        sa.PrimaryKeyConstraint('descrip_norm'),
    )

    # stocks.origin -- non-destructive, server_default backfills existing rows
    op.add_column('stocks', sa.Column('origin', sa.String(length=20), nullable=False, server_default='manual'))

    # job_type enum: this feature's value, plus a pre-existing gap fixed
    # opportunistically -- 'backfill_filesbb' was added to the Python model
    # and wired into jobs/pipelines.py + api/pipelines.py on Day 5 but never
    # migrated into the DB enum (verified live via pg_enum: only
    # download_range/process_pending/daily_pipeline existed), so
    # POST /pipelines/backfill was failing at runtime.
    op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'backfill_filesbb'")
    op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'load_dividendos'")


def downgrade() -> None:
    """Downgrade schema."""
    # Postgres can't drop enum values; downgrade leaves job_type's extra
    # labels in place (harmless) and reverts everything else.
    op.drop_column('stocks', 'origin')
    op.drop_table('corporate_action_override')
    op.drop_table('dividend_override')
    op.drop_table('corporate_actions_review')
    op.drop_table('dividends')
    op.drop_table('corporate_action_type')
    op.drop_table('dividend_type')
