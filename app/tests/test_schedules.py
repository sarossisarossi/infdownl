from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.jobs.schedules import _scheduler
from app.main import app
from app.models import ScheduleConfig


def _cleanup():
    db = SessionLocal()
    try:
        db.query(ScheduleConfig).delete()
        db.commit()
    finally:
        db.close()


def test_schedule_seeded_from_settings_default():
    _cleanup()
    try:
        with TestClient(app) as client:
            resp = client.get("/api/schedules")
            assert resp.status_code == 200
            body = resp.json()
            assert body["enabled"] is True
            assert body["cron"] == "30 18 * * 1-5"
            assert _scheduler.get_job("daily_pipeline") is not None
    finally:
        _cleanup()


def test_schedule_update_reschedules_job():
    _cleanup()
    try:
        with TestClient(app) as client:
            resp = client.put("/api/schedules", json={"enabled": True, "cron": "0 20 * * 1-5"})
            assert resp.status_code == 200
            assert resp.json()["cron"] == "0 20 * * 1-5"

            job = _scheduler.get_job("daily_pipeline")
            assert job is not None
            assert "20" in str(job.trigger)

            resp = client.put("/api/schedules", json={"enabled": False, "cron": "0 20 * * 1-5"})
            assert resp.status_code == 200
            assert _scheduler.get_job("daily_pipeline") is None
    finally:
        _cleanup()


def test_schedule_update_rejects_malformed_cron_without_persisting_it():
    _cleanup()
    try:
        with TestClient(app) as client:
            good = client.get("/api/schedules").json()

            resp = client.put("/api/schedules", json={"enabled": True, "cron": "not a cron"})
            assert resp.status_code == 422

            # rejected update must not have overwritten the stored config
            assert client.get("/api/schedules").json()["cron"] == good["cron"]
    finally:
        _cleanup()
