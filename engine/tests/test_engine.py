import engine


def test_engine_is_importable() -> None:
    assert engine.PACKAGE_NAME == "engine"
