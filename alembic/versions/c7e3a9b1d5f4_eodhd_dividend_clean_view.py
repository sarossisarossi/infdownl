"""vista eodhd.dividend_clean: el valor de relleno 99999.99999 de EODHD pasa a NULL

Revision ID: c7e3a9b1d5f4
Revises: b5d1f3a7c9e2
Create Date: 2026-12-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'c7e3a9b1d5f4'
down_revision: Union[str, Sequence[str], None] = 'b5d1f3a7c9e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Regla automática (mismo criterio que app.ingest.eodhd_eod.is_placeholder): EODHD usa 99999.99999 como
    # relleno cuando no tiene el monto. La tabla guarda lo recibido; esta vista es la que deben leer los cálculos.
    op.execute("""
        CREATE VIEW eodhd.dividend_clean AS
        SELECT exchange_code, code, date, seq,
               CASE WHEN abs(value - 99999.99999) < 1e-6 THEN NULL ELSE value END AS value,
               CASE WHEN abs(unadjusted_value - 99999.99999) < 1e-6 THEN NULL ELSE unadjusted_value END
                   AS unadjusted_value,
               coalesce(abs(value - 99999.99999) < 1e-6, false) AS value_invalid,
               coalesce(abs(unadjusted_value - 99999.99999) < 1e-6, false) AS unadjusted_invalid,
               currency, declaration_date, record_date, payment_date, period,
               first_seen_at, last_seen_at, removed_at
        FROM eodhd.dividend
        WHERE removed_at IS NULL
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS eodhd.dividend_clean")
