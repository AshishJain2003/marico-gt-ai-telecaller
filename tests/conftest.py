import pytest

from app.db import connect
from app.ingest import ingest
from app.domain.repo import Repo
from app.domain.inventory import Inventory
from app.domain.recommender import Recommender


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    ingest(c, write_report=False)
    yield c
    c.close()


@pytest.fixture()
def repo(conn):
    return Repo(conn)


@pytest.fixture()
def inv(conn):
    return Inventory(conn)


@pytest.fixture()
def rec(repo, inv):
    return Recommender(repo, inv)
