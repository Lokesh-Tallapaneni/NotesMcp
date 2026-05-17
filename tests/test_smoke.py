import notesmcp


def test_package_importable() -> None:
    assert notesmcp.__version__ == "0.1.0"
