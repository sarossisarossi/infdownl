from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.db import get_db
from app.jobs.schedules import apply_config, get_or_create_config, parse_cron

router = APIRouter()


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    enabled: bool
    cron: str


class ScheduleUpdate(BaseModel):
    enabled: bool
    cron: str


@router.get("/schedules", response_model=ScheduleOut)
def get_schedule(db: Session = Depends(get_db)):
    return get_or_create_config(db)


@router.put("/schedules", response_model=ScheduleOut)
def update_schedule(body: ScheduleUpdate, db: Session = Depends(get_db)):
    try:
        parse_cron(body.cron)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from None

    config = get_or_create_config(db)
    config.enabled = body.enabled
    config.cron = body.cron
    db.commit()
    db.refresh(config)
    apply_config(config)
    return config
