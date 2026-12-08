"""The database of the ADR-0454 named business tests: SQLite, then PostgreSQL (gate P2).

A test module that imports `fixture_sqlite_and_postgres_engine` runs each test that takes
`sqlite_engine` (directly or through a fixture) twice: on SQLite, and on PostgreSQL with its
row-level security policies. Without `SELECTA_TEST_POSTGRES_URL` the PostgreSQL run skips. CI's
"Cloud / PostgreSQL for the other cloud-engine tests" job finds these modules by the words
`postgres_engine` in them and runs them there.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from cloud_db import ENGINE_KINDS, either_engine
from sqlalchemy.engine import Engine


@pytest.fixture(name="sqlite_engine", params=ENGINE_KINDS)
def fixture_sqlite_and_postgres_engine(request, tmp_path) -> Iterator[Engine]:
    yield from either_engine(request, tmp_path)
