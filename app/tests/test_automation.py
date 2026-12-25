from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.jobs import automation as A


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_sesiones_cerradas_us_con_feriado():
    # miércoles 24-12-2026 05:45 en Chile = 08:45 UTC: la sesión del 24 (cierra 13:00) aún no pasa; el 25 es feriado
    assert A.closed_sessions("US", utc(2026, 12, 24, 8, 45), 3) == [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)]
    # sábado 26: la última sesión es la del 24 (cierre anticipado) y el 25 no cuenta
    assert A.closed_sessions("US", utc(2026, 12, 26, 8, 45), 2) == [date(2026, 12, 23), date(2026, 12, 24)]


def test_sesiones_cerradas_sn_no_incluye_la_de_hoy_antes_del_cierre():
    last = A.closed_sessions("SN", utc(2026, 12, 23, 8, 45), 1)[0]  # 05:45 en Chile
    assert last == date(2026, 12, 22)


def test_dias_validos():
    assert A.valid_days("*") and A.valid_days("thu") and A.valid_days("mon,fri")
    assert not A.valid_days("") and not A.valid_days("jueves") and not A.valid_days("mon,xyz")


def test_hora_en_chile_sigue_el_horario_de_verano():
    cfg = SimpleNamespace(hour=5, minute=45, days="thu")
    t = A.trigger(cfg)
    verano = t.get_next_fire_time(None, datetime(2026, 12, 20, tzinfo=timezone.utc))
    invierno = t.get_next_fire_time(None, datetime(2026, 7, 1, tzinfo=timezone.utc))
    assert verano.hour == 5 and verano.utcoffset().total_seconds() == -3 * 3600 and verano.weekday() == 3
    assert invierno.hour == 5 and invierno.utcoffset().total_seconds() == -4 * 3600
