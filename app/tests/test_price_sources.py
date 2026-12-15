from datetime import date

from app.store.price_sources import adjusted, consolidated, filled


def d(day):
    return date(2024, 1, day)


def afp(*pts):
    return [{"fecha": d(day), "precio": p} for day, p in pts]


def serie(*pts):
    return [d(day) for day, _ in pts], [p for _, p in pts]


DAYS = [d(2), d(3), d(4), d(5)]


def pick(rows):
    return [(r["precio"], r["fuente"]) for r in rows]


def test_order_boletin_eodhd_afp_and_afp_is_next_day():
    out = consolidated(DAYS[:3], serie((2, 100)), serie((3, 101)), afp((3, 90), (4, 102), (5, 103)), [])
    assert pick(out) == [(100, "boletin"), (101, "eodhd"), (103, "afp")]


def test_eodhd_far_from_afp_is_discarded():
    out = consolidated([d(2)], None, serie((2, 60)), afp((3, 100)), [])
    assert pick(out) == [(100, "afp")]


def test_afp_far_from_older_price_keeps_older_price_unless_corporate_action():
    args = (DAYS[:2], serie((2, 100)), None, afp((3, 100), (4, 150)))
    assert pick(consolidated(*args, [])) == [(100, "boletin"), (100, "pegado")]
    assert pick(consolidated(*args, [d(2)])) == [(100, "boletin"), (150, "afp")]


def test_filled_repeats_last_close_until_last_trade():
    out = filled(serie((2, 10), (4, 11)), DAYS)
    assert [(r["fecha"], r["precio"]) for r in out] == [(d(2), 10), (d(3), 10), (d(4), 11)]


def test_adjusted_starts_in_2016():
    rows = adjusted(([date(2015, 12, 30), d(2)], [1.0, 2.0]))
    assert [r["precio_ajustado_div"] for r in rows] == [2.0]


def test_afp_on_another_scale_than_boletin_is_not_used():
    out = consolidated(DAYS[:3], serie((3, 0.03)), None, afp((3, 107.0), (4, 107.0), (5, 107.0)), [])
    assert pick(out) == [(0.03, "boletin")]
