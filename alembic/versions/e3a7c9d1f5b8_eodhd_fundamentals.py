"""eodhd: tablas de fundamentales (fund_download, fund_general, fund_statement, fund_shares, fund_earnings,
fund_snapshot)

Revision ID: e3a7c9d1f5b8
Revises: d8f4b2c6e0a3
Create Date: 2026-12-02 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = 'e3a7c9d1f5b8'
down_revision: Union[str, Sequence[str], None] = 'd8f4b2c6e0a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        'fund_download',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('http_code', sa.Integer(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('calls', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('bytes', sa.Integer(), nullable=True),
        sa.Column('gz_bytes', sa.Integer(), nullable=True),
        sa.Column('fetched_at', TS, nullable=True),
        sa.Column('ok_at', TS, nullable=True),
        sa.Column('loaded_at', TS, nullable=True),
        sa.Column('n_periods', sa.Integer(), nullable=True),
        sa.Column('first_period', sa.Date(), nullable=True),
        sa.Column('last_period', sa.Date(), nullable=True),
        sa.Column('next_retry_at', TS, nullable=True),
        sa.Column('error', sa.String(length=None), nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code'),
        schema='eodhd',
    )
    op.create_table(
        'fund_general',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=None), nullable=True),
        sa.Column('type', sa.String(length=64), nullable=True),
        sa.Column('exchange', sa.String(length=64), nullable=True),
        sa.Column('country_iso', sa.String(length=8), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('isin', sa.String(length=32), nullable=True),
        sa.Column('cusip', sa.String(length=32), nullable=True),
        sa.Column('cik', sa.String(length=32), nullable=True),
        sa.Column('lei', sa.String(length=32), nullable=True),
        sa.Column('primary_ticker', sa.String(length=64), nullable=True),
        sa.Column('sector', sa.String(length=128), nullable=True),
        sa.Column('industry', sa.String(length=128), nullable=True),
        sa.Column('gic_sector', sa.String(length=128), nullable=True),
        sa.Column('gic_group', sa.String(length=128), nullable=True),
        sa.Column('gic_industry', sa.String(length=128), nullable=True),
        sa.Column('gic_sub_industry', sa.String(length=128), nullable=True),
        sa.Column('description', sa.String(length=None), nullable=True),
        sa.Column('web_url', sa.String(length=None), nullable=True),
        sa.Column('employees', sa.Integer(), nullable=True),
        sa.Column('ipo_date', sa.Date(), nullable=True),
        sa.Column('fiscal_year_end', sa.String(length=16), nullable=True),
        sa.Column('is_delisted', sa.Boolean(), nullable=True),
        sa.Column('delisted_date', sa.Date(), nullable=True),
        sa.Column('eodhd_updated_at', sa.Date(), nullable=True),
        sa.Column('data', JSONB(), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.PrimaryKeyConstraint('exchange_code', 'code'),
        schema='eodhd',
    )
    op.create_table(
        'fund_statement',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('statement', sa.String(length=20), nullable=False),
        sa.Column('period_type', sa.String(length=10), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('filing_date', sa.Date(), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('total_revenue', sa.Float(), nullable=True),
        sa.Column('cost_of_revenue', sa.Float(), nullable=True),
        sa.Column('gross_profit', sa.Float(), nullable=True),
        sa.Column('operating_income', sa.Float(), nullable=True),
        sa.Column('ebit', sa.Float(), nullable=True),
        sa.Column('ebitda', sa.Float(), nullable=True),
        sa.Column('interest_expense', sa.Float(), nullable=True),
        sa.Column('income_before_tax', sa.Float(), nullable=True),
        sa.Column('income_tax_expense', sa.Float(), nullable=True),
        sa.Column('net_income', sa.Float(), nullable=True),
        sa.Column('total_assets', sa.Float(), nullable=True),
        sa.Column('total_current_assets', sa.Float(), nullable=True),
        sa.Column('total_liab', sa.Float(), nullable=True),
        sa.Column('total_current_liabilities', sa.Float(), nullable=True),
        sa.Column('total_equity', sa.Float(), nullable=True),
        sa.Column('cash_and_equivalents', sa.Float(), nullable=True),
        sa.Column('cash_and_short_term_investments', sa.Float(), nullable=True),
        sa.Column('total_debt', sa.Float(), nullable=True),
        sa.Column('long_term_debt', sa.Float(), nullable=True),
        sa.Column('net_debt', sa.Float(), nullable=True),
        sa.Column('shares_outstanding', sa.Float(), nullable=True),
        sa.Column('operating_cash_flow', sa.Float(), nullable=True),
        sa.Column('capex', sa.Float(), nullable=True),
        sa.Column('free_cash_flow', sa.Float(), nullable=True),
        sa.Column('dividends_paid', sa.Float(), nullable=True),
        sa.Column('investing_cash_flow', sa.Float(), nullable=True),
        sa.Column('financing_cash_flow', sa.Float(), nullable=True),
        sa.Column('stock_repurchase', sa.Float(), nullable=True),
        sa.Column('data', JSONB(), nullable=True),
        sa.Column('source', sa.String(length=8), nullable=False, server_default='full'),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.Column('loaded_at', TS, nullable=False),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'statement', 'period_type', 'period_end'),
        schema='eodhd',
    )
    op.create_table(
        'fund_shares',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('period_type', sa.String(length=10), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('label', sa.String(length=16), nullable=True),
        sa.Column('shares', sa.Float(), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'period_type', 'period_end'),
        schema='eodhd',
    )
    op.create_table(
        'fund_earnings',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('report_date', sa.Date(), nullable=True),
        sa.Column('before_after_market', sa.String(length=16), nullable=True),
        sa.Column('currency', sa.String(length=16), nullable=True),
        sa.Column('eps_actual', sa.Float(), nullable=True),
        sa.Column('eps_estimate', sa.Float(), nullable=True),
        sa.Column('eps_difference', sa.Float(), nullable=True),
        sa.Column('surprise_percent', sa.Float(), nullable=True),
        sa.Column('first_seen_at', TS, nullable=False),
        sa.Column('last_seen_at', TS, nullable=False),
        sa.Column('removed_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('exchange_code', 'code', 'kind', 'period_end'),
        schema='eodhd',
    )
    op.create_table(
        'fund_snapshot',
        sa.Column('exchange_code', sa.String(length=32), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('highlights', JSONB(), nullable=True),
        sa.Column('valuation', JSONB(), nullable=True),
        sa.Column('shares_stats', JSONB(), nullable=True),
        sa.Column('technicals', JSONB(), nullable=True),
        sa.Column('splits_dividends', JSONB(), nullable=True),
        sa.Column('earnings_trend', JSONB(), nullable=True),
        sa.Column('fetched_at', TS, nullable=False),
        sa.Column('loaded_at', TS, nullable=False),
        sa.PrimaryKeyConstraint('exchange_code', 'code'),
        schema='eodhd',
    )
    op.create_index('ix_eodhd_fund_download_status', 'fund_download', ['status'], schema='eodhd')
    op.create_index('ix_eodhd_fund_general_sector', 'fund_general', ['sector'], schema='eodhd')


def downgrade() -> None:
    for t in ('fund_snapshot', 'fund_earnings', 'fund_shares', 'fund_statement', 'fund_general', 'fund_download'):
        op.drop_table(t, schema='eodhd')
