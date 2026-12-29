"""módulo Macro: esquema macro (fuentes, indicadores, observaciones con vintages, cálculos, calendario, log)

Revision ID: d5f1b3c9e7a4
Revises: c4e0a2b8d6f3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "d5f1b3c9e7a4"
down_revision = "c4e0a2b8d6f3"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE job_type ADD VALUE IF NOT EXISTS 'macro_update'")
    op.execute("CREATE SCHEMA IF NOT EXISTS macro")
    op.create_table("source", sa.Column("code", sa.String(16), primary_key=True), sa.Column("name", sa.String(128), nullable=False),
                    sa.Column("url", sa.String(256)), sa.Column("notes", sa.Text), schema="macro")
    op.create_table("release", sa.Column("id", sa.Integer, primary_key=True, autoincrement=False), sa.Column("name", sa.String(256), nullable=False),
                    sa.Column("link", sa.String(512)), sa.Column("updated_at", TS, nullable=False), schema="macro")
    op.create_table("release_date", sa.Column("release_id", sa.Integer, sa.ForeignKey("macro.release.id"), primary_key=True),
                    sa.Column("date", sa.Date, primary_key=True), sa.Column("first_seen_at", TS, nullable=False), schema="macro")
    op.create_index("ix_macro_release_date_date", "release_date", ["date"], schema="macro")
    op.create_table(
        "indicator",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(48), nullable=False, unique=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("country", sa.String(8), nullable=False, server_default="US"),
        sa.Column("source", sa.String(16), sa.ForeignKey("macro.source.code"), nullable=False),
        sa.Column("source_series_id", sa.String(64), nullable=False),
        sa.Column("unit", sa.String(256)), sa.Column("unit_short", sa.String(64)),
        sa.Column("frequency", sa.String(64)), sa.Column("frequency_short", sa.String(8)),
        sa.Column("seasonal_adjustment", sa.String(64)),
        sa.Column("vintage_mode", sa.String(8), nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("release_id", sa.Integer, sa.ForeignKey("macro.release.id")),
        sa.Column("observation_start", sa.Date), sa.Column("observation_end", sa.Date),
        sa.Column("source_last_updated", TS), sa.Column("last_success_at", TS), sa.Column("last_attempt_at", TS),
        sa.Column("last_error", sa.Text),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", TS, nullable=False), sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("source", "source_series_id", name="uq_macro_indicator_source_series"),
        schema="macro",
    )
    op.create_index("ix_macro_indicator_category", "indicator", ["category"], schema="macro")
    op.create_table(
        "observation",
        sa.Column("indicator_id", sa.Integer, sa.ForeignKey("macro.indicator.id"), primary_key=True),
        sa.Column("observation_date", sa.Date, primary_key=True),
        sa.Column("realtime_start", sa.Date, primary_key=True),
        sa.Column("realtime_end", sa.Date, nullable=False),
        sa.Column("value", sa.Float),
        sa.Column("fetched_at", TS, nullable=False),
        sa.CheckConstraint("realtime_end >= realtime_start", name="ck_macro_observation_realtime"),
        schema="macro",
    )
    op.create_index("ix_macro_observation_current", "observation", ["indicator_id", "observation_date"],
                    schema="macro", postgresql_where=sa.text("realtime_end = '9999-12-31'"), unique=True)
    op.create_table(
        "calculation",
        sa.Column("indicator_id", sa.Integer, sa.ForeignKey("macro.indicator.id"), primary_key=True),
        sa.Column("calculation_code", sa.String(48), primary_key=True),
        sa.Column("calculation_version", sa.Integer, primary_key=True),
        sa.Column("observation_date", sa.Date, primary_key=True),
        sa.Column("value", sa.Float),
        sa.Column("computed_at", TS, nullable=False),
        schema="macro",
    )
    op.create_table(
        "update_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("job_id", UUID(as_uuid=True)),
        sa.Column("indicator_code", sa.String(48), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("started_at", TS, nullable=False), sa.Column("finished_at", TS),
        sa.Column("obs_start", sa.Date), sa.Column("obs_end", sa.Date),
        *[sa.Column(c, sa.Integer, nullable=False, server_default="0") for c in
          ("rows_received", "rows_new", "rows_revised", "rows_closed", "rows_conflict", "rows_failed", "api_calls")],
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("message", sa.Text),
        schema="macro",
    )
    op.create_index("ix_macro_update_log_code", "update_log", ["indicator_code", "started_at"], schema="macro")
    # Valor vigente y primera publicación de cada fecha (para backtests sin mirar el futuro).
    op.execute("""CREATE VIEW macro.observation_latest AS
        SELECT indicator_id, observation_date, realtime_start, value FROM macro.observation WHERE realtime_end = '9999-12-31'""")
    op.execute("""CREATE VIEW macro.observation_first AS
        SELECT DISTINCT ON (indicator_id, observation_date) indicator_id, observation_date, realtime_start AS first_release, value AS first_value
        FROM macro.observation ORDER BY indicator_id, observation_date, realtime_start""")
    op.execute("""INSERT INTO macro.source (code, name, url, notes) VALUES
        ('fred', 'FRED / ALFRED (Federal Reserve Bank of St. Louis)', 'https://fred.stlouisfed.org/docs/api/fred/',
         'Fuente central. 120 llamadas por minuto por clave. Vintages en ALFRED.'),
        ('eodhd', 'EODHD (precios de mercado ya descargados)', 'https://eodhd.com',
         'No se copia: los valores se leen de eodhd.eod_price.')""")


def downgrade() -> None:
    op.execute("DROP SCHEMA macro CASCADE")
