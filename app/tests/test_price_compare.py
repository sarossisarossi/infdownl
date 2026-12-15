from app.store.price_compare import explain


def test_explanation_priority():
    ev = [{"action_type": "rights_issue", "applied": False, "reason": "x"}]
    assert "no aplicado" in explain(ev, True, [(1, 1)])
    assert "no registra transacción" in explain([], False, [(1, 2)])
    assert "no es el del boletín" in explain([], True, [(100, 100), (100, 60)])
    assert "ajusta distinto" in explain([], True, [(100, 100.5)])
