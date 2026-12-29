"""Configuración › descargas automáticas de EODHD."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.jobs import automation as A
from app.jobs.runner import submit_job
from app.jobs.schedules import apply_automation, next_run
from app.models import AutomationTask, Job, JobStatus, JobType

router = APIRouter(prefix="/automation", tags=["automation"])


def _last_job(db: Session, task: str) -> Job | None:
    return db.query(Job).filter(Job.type == JobType.automation, Job.params["task"].as_string() == task) \
        .order_by(Job.created_at.desc()).first()


def _out(db: Session, c: AutomationTask) -> dict:
    j = _last_job(db, c.id)
    meta = A.TASKS[c.id]
    return {"id": c.id, "name": meta["name"], "help": meta["help"], "enabled": c.enabled, "hour": c.hour,
            "minute": c.minute, "days": c.days, "params": c.params, "next_run": next_run(c.id) if c.enabled else None,
            "last": None if j is None else {"job_id": str(j.id), "status": j.status.value, "created_at": j.created_at,
                                            "finished_at": j.finished_at,
                                            "log_tail": "\n".join((j.log or "").strip().split("\n")[-6:])}}


@router.get("")
def list_tasks(db: Session = Depends(get_db)) -> dict:
    rows = {c.id: c for c in db.query(AutomationTask)}
    return {"timezone": "America/Santiago", "day_labels": A.DAY_LABEL,
            "tasks": [_out(db, rows[i]) for i in A.TASKS if i in rows]}


SUMMARY_MARKS = ("calendario FRED", "FOMC", "consultas =", "fin:", "ERROR", "trimestre nuevo", "por actualizar", "series de Monedas", "no hay sesiones", "falló")


@router.get("/runs")
def runs(limit: int = 40, task: str | None = None, db: Session = Depends(get_db)) -> list[dict]:
    """Historial de ejecuciones (programadas y manuales): cuándo, cuánto tardó, cómo terminó y las líneas clave."""
    q = db.query(Job).filter(Job.type == JobType.automation)
    if task:
        q = q.filter(Job.params["task"].as_string() == task)
    out = []
    for j in q.order_by(Job.created_at.desc()).limit(max(1, min(limit, 200))):
        lines = (j.log or "").strip().split("\n")
        t = (j.params or {}).get("task")
        out.append({"job_id": str(j.id), "task": t, "name": A.TASKS.get(t, {}).get("name", t), "status": j.status.value,
                    "created_at": j.created_at, "started_at": j.started_at, "finished_at": j.finished_at,
                    "summary": [x for x in lines if any(m in x for m in SUMMARY_MARKS)][:12],
                    "log": (j.log or "")[-20000:]})
    return out


class TaskIn(BaseModel):
    enabled: bool
    hour: int
    minute: int
    days: str
    params: dict | None = None


@router.put("/{task}")
def update_task(task: str, body: TaskIn, db: Session = Depends(get_db)) -> dict:
    c = db.get(AutomationTask, task)
    if c is None:
        raise HTTPException(404, "tarea desconocida")
    if not (0 <= body.hour <= 23 and 0 <= body.minute <= 59):
        raise HTTPException(422, "hora inválida")
    if not A.valid_days(body.days):
        raise HTTPException(422, "días: «*» o mon,tue,wed,thu,fri,sat,sun")
    p = dict(c.params or {})
    if body.params:
        if task == "bulk":
            ex = [e for e in body.params.get("exchanges", p.get("exchanges")) if e in A.EXCHANGES]
            kinds = [k for k in body.params.get("kinds", p.get("kinds")) if k in ("eod", "dividends", "splits")]
            n = int(body.params.get("sessions", p.get("sessions", 5)))
            if not ex or not kinds or not 1 <= n <= 20:
                raise HTTPException(422, "elija al menos una bolsa y un tipo; sesiones entre 1 y 20")
            p = {"exchanges": ex, "kinds": kinds, "sessions": n}
        elif task == "fund_updates":
            n = int(body.params.get("days", p.get("days", 7)))
            if not 1 <= n <= 92:
                raise HTTPException(422, "días entre 1 y 92")
            p = {**p, "days": n}
    c.enabled, c.hour, c.minute, c.days, c.params = body.enabled, body.hour, body.minute, body.days, p
    c.updated_at = datetime.now(timezone.utc)
    db.commit()
    apply_automation(c)
    return _out(db, c)


@router.get("/{task}/preview")
def preview(task: str, db: Session = Depends(get_db)) -> dict:
    """Qué pediría hoy la tarea y cuánta cuota gastaría (no llama a EODHD)."""
    c = db.get(AutomationTask, task)
    if c is None:
        raise HTTPException(404, "tarea desconocida")
    if task == "bulk":
        items = A.bulk_plan(db, c.params)
        return {"items": items, "calls": sum(i["n_calls"] for i in items)}
    if task == "mercado":
        n = len(A.mercado_pairs(db))
        return {"series": n, "calls": n}
    if task == "macro":
        from app.ingest.macro_catalog import CATALOG
        n = sum(1 for e in CATALOG if e.source != "eodhd")
        return {"series": n, "calls": 0, "note": "FRED (gratis, 1–3 llamadas por serie que cambió); no usa cuota de EODHD"}
    return {"calls": None}


@router.post("/{task}/run", status_code=202)
def run_now(task: str, db: Session = Depends(get_db)) -> dict:
    if db.get(AutomationTask, task) is None:
        raise HTTPException(404, "tarea desconocida")
    last = _last_job(db, task)
    if last and last.status in (JobStatus.pending, JobStatus.running):
        raise HTTPException(409, f"ya hay una ejecución en curso (job {last.id})")
    return {"job_id": str(submit_job(JobType.automation, {"task": task}))}
