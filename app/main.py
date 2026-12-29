from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import afp, analisis, analysis, dividends, documents, eodhd, eodhd_fund, health, intraday, intraday_quality, automation, jobs, macro, options, options_intraday, options_radar, pipelines, returns, safp, schedules
from app.jobs.schedules import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_scheduler()
    yield
    stop_scheduler()


def create_app() -> FastAPI:
    app = FastAPI(title="mdhub", lifespan=lifespan)
    app.include_router(health.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(jobs.router, prefix="/api")
    app.include_router(pipelines.router, prefix="/api")
    app.include_router(schedules.router, prefix="/api")
    app.include_router(analysis.router, prefix="/api")
    app.include_router(intraday.router, prefix="/api")
    app.include_router(intraday_quality.router, prefix="/api")
    app.include_router(options.router, prefix="/api")
    app.include_router(options_radar.router, prefix="/api")
    app.include_router(options_intraday.router, prefix="/api")
    app.include_router(macro.router, prefix="/api")
    app.include_router(automation.router, prefix="/api")
    app.include_router(dividends.router, prefix="/api")
    app.include_router(safp.router, prefix="/api")
    app.include_router(returns.router, prefix="/api")
    app.include_router(afp.router, prefix="/api")
    app.include_router(analisis.router, prefix="/api")
    app.include_router(eodhd.bulk_router, prefix="/api")  # antes que eodhd.router (rutas /eodhd/{kind}/…)
    app.include_router(eodhd_fund.router, prefix="/api")  # también antes que eodhd.router
    app.include_router(eodhd.router, prefix="/api")
    return app


app = create_app()
