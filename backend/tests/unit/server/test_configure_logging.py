"""``configure_logging()`` runs twice in one process: once before uvicorn, once in the app start."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from loguru import logger

from styrmin_backend.server.logging import REDACTED, configure_logging

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def remove_sinks() -> Iterator[None]:
    """Remove the stderr sink that ``configure_logging()`` adds, so it outlives no test."""
    yield
    logger.remove()


def test_configure_logging_twice_adds_one_sink(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    logger.info("configured twice")

    assert capsys.readouterr().err.count("configured twice") == 1


def test_configure_logging_redacts_sensitive_fields() -> None:
    configure_logging("INFO")
    extras: list[dict] = []
    sink = logger.add(lambda message: extras.append(message.record["extra"]))
    try:
        logger.bind(password="hunter2").info("login")
    finally:
        logger.remove(sink)

    assert extras == [{"password": REDACTED}]
