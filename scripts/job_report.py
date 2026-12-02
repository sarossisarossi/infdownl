"""Report unfinished jobs for end.sh.

usage: job_report.py report   -> prints one line per pending/running job
       job_report.py active   -> prints how many started in the last 15 minutes

A job is ACTIVA if it started in the last 15 minutes. Older pending/running
jobs are HUERFANA: the backend that ran them was stopped, its threads are gone,
but the database row still says running. They are never finished automatically.
"""
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

API = "http://127.0.0.1:8000/api/jobs"
WINDOW = timedelta(minutes=15)


def load_open_jobs():
    with urllib.request.urlopen(API, timeout=3) as r:
        rows = json.load(r)
    return [r for r in rows if r.get("status") in ("pending", "running")]


def started(r):
    raw = r.get("started_at") or r.get("created_at")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def main(mode):
    try:
        open_jobs = load_open_jobs()
    except Exception as e:  # API down or not answering
        if mode == "active":
            print(0)
        else:
            print(f"Jobs: the API did not answer ({e.__class__.__name__}), unfinished jobs not checked.")
        return
    now = datetime.now(timezone.utc)
    if mode == "active":
        print(sum(1 for r in open_jobs if now - started(r) < WINDOW))
        return
    if not open_jobs:
        return
    print(f"Jobs still marked pending or running in the database: {len(open_jobs)}")
    for r in open_jobs:
        t = started(r)
        age = now - t
        state = "ACTIVA" if age < WINDOW else "HUERFANA"
        hours = int(age.total_seconds() // 3600)
        days = age.days
        ago = f"{days} d" if days >= 1 else f"{hours} h" if hours >= 1 else f"{int(age.total_seconds() // 60)} min"
        progress = f"{r.get('progress_current', 0)}/{r.get('progress_total', 0)}"
        log_lines = (r.get("log") or "").strip().splitlines()
        last = log_lines[-1][:100] if log_lines else "(sin log)"
        print(f"  [{state}] {r.get('type')}  id={r.get('id', '')[:8]}  status={r.get('status')}")
        print(f"      creado: {(r.get('created_at') or '')[:16].replace('T', ' ')}   "
              f"iniciado: {t.strftime('%Y-%m-%d %H:%M')} (hace {ago})   progreso: {progress}")
        params = r.get("params") or {}
        if params:
            print(f"      parámetros: {json.dumps(params, ensure_ascii=False)}")
        print(f"      última línea del log: {last}")
    if any(now - started(r) >= WINDOW for r in open_jobs):
        print("HUERFANA: se quedaron marcadas como en curso porque el backend se detuvo mientras corrían.")
        print("          No terminan solas; no se modifican aquí.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "report")
