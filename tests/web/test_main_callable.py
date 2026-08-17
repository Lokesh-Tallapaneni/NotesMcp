from notesmcp.entrypoint import main


def test_main_is_callable() -> None:
    assert callable(main)
