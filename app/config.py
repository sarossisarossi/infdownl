from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = "postgresql+psycopg2://mdhub:mdhub@localhost:5432/mdhub"
    data_dir: Path = Path("/mnt/data/projects/datappl/data")
    download_delay_min_seconds: float = 0
    download_delay_max_seconds: float = 15
    daily_pipeline_cron: str = "30 18 * * 1-5"
    # Descarga diaria de precios SAFP (hora local del servidor, 06:00 todos los días).
    safp_cron: str = "0 6 * * *"
    # Retornos mensuales: días 1 a 5 de cada mes, después de la descarga SAFP (repetirlo corrige un cierre
    # que llegó tarde; el cálculo es completo e idempotente).
    monthly_returns_cron: str = "30 7 1-5 * *"
    # Fotos de opciones (pestaña Opciones): 15:45 de Nueva York en días hábiles. options_auto la enciende.
    options_auto: bool = True
    options_cron: str = "45 15 * * mon-fri"
    safp_dir: Path = Path(__file__).resolve().parent.parent / "preciosSafp"
    # Carteras AFP: carpetas chistAFP* (origen, solo lectura) y output/consolidado_afp.parquet (pestañas AFP).
    afp_root: Path = Path("/mnt/data/projects/AfpAnalisis")
    # Cartera agregada (spensiones.cl): segundos entre pedidos al sitio, para no cargarlo.
    afp_agg_delay_seconds: float = 3
    # Resultados de la sección Análisis (parquet por bolsa), p. ej. monto_transado_US.parquet.
    analysis_dir: Path = Path(__file__).resolve().parent.parent / "data" / "analisis"
    # Velas intradía de EODHD (Parquet por ticker y año): en un disco aparte de la base. Para moverlas basta copiar la
    # carpeta y cambiar esta ruta (INTRADAY_DIR en .env); no hace falta volver a descargar.
    intraday_dir: Path = Path("/mnt/data/mdhub_intraday")
    intraday_daily_cap: int = 50_000  # tope de llamadas intradía por día GMT (INTRADAY_DAILY_CAP; 0 = sin tope)
    # Token EODHD (pestaña EODHD y scripts/eodhd_check.py). Nunca se muestra ni se registra.
    eodhd_api_token: str | None = None
    # Límite de EODHD: 1000 llamadas por minuto por token. Se deja margen; lo respeta todo el proceso backend
    # (listas y precios). Un script corriendo a la vez en otra terminal NO comparte este contador.
    eodhd_max_requests_per_minute: int = 950
    # Descargas de precios en paralelo (~1,7 s por ticker largo: 16 hilos ≈ 550/min; el limitador pone el techo).
    eodhd_eod_workers: int = 16
    # FRED (St. Louis Fed), módulo Macro. FRED_API_KEY en .env; nunca se muestra ni se registra.
    fred_api_key: str | None = None
    # FRED permite 120 llamadas por minuto por clave; se deja margen.
    fred_max_requests_per_minute: int = 100
    # Desde cuándo se baja la historia de las series macro (configurable: MACRO_HISTORY_START).
    macro_history_start: str = "1990-01-01"


@lru_cache
def get_settings() -> Settings:
    return Settings()
