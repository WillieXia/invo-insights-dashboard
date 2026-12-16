import pytest
from fastapi.testclient import TestClient

from app.db import get_pool
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    get_pool().close()
