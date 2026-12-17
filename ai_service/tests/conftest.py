import pytest


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--real-models", action="store_true", help="run tests that call a real model")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real_model: calls a real model; opt-in with --real-models")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--real-models"):
        return
    skip = pytest.mark.skip(reason="real model: opt in with --real-models")
    for item in items:
        if "real_model" in item.keywords:
            item.add_marker(skip)
