"""Unit and route tests run without a database. RUN_DB_TESTS=1 also runs the tests marked `db`,
which reset the demo data in DATABASE_URL."""

from __future__ import annotations

import os

import pytest

RUN_DB = os.environ.get("RUN_DB_TESTS") == "1"
if not RUN_DB:
    # Set before app.config reads .env (it never overrides a variable that is already set).
    os.environ["DATABASE_URL"] = ""


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if RUN_DB:
        return
    skip = pytest.mark.skip(reason="database test: set RUN_DB_TESTS=1 (resets the demo data)")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)
