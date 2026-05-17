from notesmcp.web.app import main


def test_main_is_callable() -> None:
    assert callable(main)
