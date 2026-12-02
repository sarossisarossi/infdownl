import io
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.ingest import safp
from app.jobs.schedules import SAFP_JOB_ID, _scheduler
from app.main import app


def make_zip(name: str, body: bytes = b"A;B;C\n" * 100) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, body)
        zf.writestr("leeme.pdf", b"no debe guardarse")
    return buf.getvalue()


class Resp:
    def __init__(self, status=200, headers=None, content=b""):
        self.status_code, self.headers, self.content = status, headers or {}, content


class FakeSession:
    def __init__(self, head, get=None):
        self._head, self._get = head, get
        self.gets = 0

    def head(self, url, **kw):
        return self._head

    def get(self, url, **kw):
        self.gets += 1
        return self._get


def test_url_uses_spanish_month():
    assert safp.url_for(date(2026, 11, 19)).endswith("namefile=2026/nov/p20261119.zip")
    assert safp.url_for(date(2001, 1, 3)).endswith("namefile=2001/ene/p20010103.zip")
    assert "2024/dic/" in safp.url_for(date(2024, 12, 16))


def test_fetch_day_saves_only_txt_from_zip():
    z = make_zip("p20261119.txt")
    s = FakeSession(Resp(200, {"content-type": "application/zip;", "content-length": str(len(z))}),
                    Resp(200, content=z))
    assert safp.fetch_day(s, date(2026, 11, 19)) == b"A;B;C\n" * 100


def test_fetch_day_redirect_means_missing_and_does_not_download():
    s = FakeSession(Resp(302, {"location": "/405"}))
    assert safp.fetch_day(s, date(2026, 11, 21)) is None
    assert s.gets == 0


def test_fetch_day_tiny_or_non_zip_is_missing():
    s = FakeSession(Resp(200, {"content-type": "application/zip", "content-length": "50"}))
    assert safp.fetch_day(s, date(2026, 11, 19)) is None
    s = FakeSession(Resp(200, {"content-type": "text/html", "content-length": "5000"}))
    assert safp.fetch_day(s, date(2026, 11, 19)) is None
    assert s.gets == 0


def test_fetch_day_size_mismatch_raises(monkeypatch):
    monkeypatch.setattr(safp.time, "sleep", lambda s: None)
    z = make_zip("p20261119.txt")
    s = FakeSession(Resp(200, {"content-type": "application/zip", "content-length": str(len(z) + 10)}),
                    Resp(200, content=z))
    with pytest.raises(RuntimeError):
        safp.fetch_day(s, date(2026, 11, 19), retries=2)


def test_run_downloads_skips_existing_and_remembers_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(safp.time, "sleep", lambda s: None)
    calls = []

    def fake(session, d):
        calls.append(d)
        return None if d == date(2024, 1, 3) else b"datos"

    today = date(2024, 6, 1)
    stats = safp.run(date(2024, 1, 1), date(2024, 1, 5), tmp_path, 0, today, say=lambda m: None, fetch=fake)
    # 1-5 ene 2024 = lunes a viernes: 4 con dato, 1 sin dato
    assert stats["descargados"] == 4 and stats["sin_dato"] == 1 and stats["errores"] == 0
    assert (tmp_path / "p20240102.txt").read_bytes() == b"datos"
    assert not list(tmp_path.glob("*.part"))

    calls.clear()
    stats = safp.run(date(2024, 1, 1), date(2024, 1, 5), tmp_path, 0, today, say=lambda m: None, fetch=fake)
    assert calls == [] and stats["existentes"] == 4 and stats["saltados"] == 1  # el feriado antiguo no se reconsulta


def test_run_recent_missing_is_retried_and_errors_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(safp.time, "sleep", lambda s: None)
    today = date(2026, 11, 20)
    safp.run(date(2026, 11, 19), date(2026, 11, 19), tmp_path, 0, today, say=lambda m: None,
             fetch=lambda s, d: None)
    seen = []

    def fake(s, d):
        seen.append(d)
        return b"x"

    stats = safp.run(date(2026, 11, 19), date(2026, 11, 19), tmp_path, 0, today, say=lambda m: None, fetch=fake)
    assert seen == [date(2026, 11, 19)] and stats["descargados"] == 1
    assert safp.load_missing(tmp_path) == set()

    def boom(s, d):
        raise RuntimeError("caído")

    stats = safp.run(date(2026, 11, 18), date(2026, 11, 18), tmp_path, 0, today, say=lambda m: None, fetch=boom)
    assert stats["errores"] == 1 and stats["fallidos"] == ["2026-11-18"]


def test_recent_days_state_and_summary(tmp_path):
    today = date(2026, 11, 20)  # viernes
    (tmp_path / "p20261119.txt").write_text("x")
    (tmp_path / "p20261118.txt").write_text("x")
    safp.save_missing(tmp_path, {date(2026, 11, 17)})
    st = {d["date"]: d["state"] for d in safp.recent_days_state(tmp_path, today, days=4)}
    assert st == {"2026-11-16": "pendiente", "2026-11-17": "sin_dato", "2026-11-18": "ok", "2026-11-19": "ok"}
    s = safp.folder_summary(tmp_path)
    assert s == {"files": 2, "first": "2026-11-18", "last": "2026-11-19"}
    assert safp.folder_summary(tmp_path / "no_existe")["files"] == 0


def test_status_endpoint_and_scheduled_job(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "safp_dir", tmp_path)
    with TestClient(app) as client:
        body = client.get("/api/safp/status").json()
        assert body["state"] in {"pendiente", "al_dia", "descargando", "error"}
        assert body["cron"] == "0 6 * * *" and body["files"] == 0 and body["next_run"] is not None
        assert _scheduler.get_job(SAFP_JOB_ID) is not None
