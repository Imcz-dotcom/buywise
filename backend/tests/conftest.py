"""Shared fixtures.

The store tools write to SQLite, so every test that touches them gets its own
throwaway database file. Without this, tests would mutate the developer's
real ``buywise.db`` and would also leak state into each other — a cart left
behind by one test silently changing another's assertions.
"""

from __future__ import annotations

import pytest

from store import db


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point the store at a fresh, empty database for each test."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    yield
