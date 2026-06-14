from notesmcp.security.session import issue, verify


def test_round_trip() -> None:
    c = issue(master_key="k")
    assert verify(c, master_key="k") is True


def test_wrong_key_rejected() -> None:
    c = issue(master_key="a")
    assert verify(c, master_key="b") is False


def test_empty_inputs_rejected() -> None:
    assert verify("", master_key="k") is False
    assert verify(None, master_key="k") is False
    assert verify(issue(master_key="k"), master_key="") is False


def test_tampered_rejected() -> None:
    c = issue(master_key="k")
    bad = c[:-3] + ("AAA" if c[-3:] != "AAA" else "BBB")
    assert verify(bad, master_key="k") is False


def test_max_age(monkeypatch) -> None:
    import time as time_module

    c = issue(master_key="k")
    real_time = time_module.time()
    monkeypatch.setattr(time_module, "time", lambda: real_time + 86_400 * 2)
    assert verify(c, master_key="k", max_age_secs=3600) is False
