from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import analysis, dividends, documents, health, jobs, pipelines, schedules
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
    app.include_router(dividends.router, prefix="/api")
    return app


app = create_app()
