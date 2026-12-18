from psycopg_pool import PoolTimeout

from app import db, queries


def test_pool_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("DB_POOL_MIN", "2")
    monkeypatch.setenv("DB_POOL_MAX", "7")
    monkeypatch.setenv("DB_POOL_TIMEOUT", "1.5")
    assert db.pool_settings() == {"min_size": 2, "max_size": 7, "timeout": 1.5}


def test_pool_defaults(monkeypatch):
    for name in ("DB_POOL_MIN", "DB_POOL_MAX", "DB_POOL_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    assert db.pool_settings() == {"min_size": 1, "max_size": 10, "timeout": 5.0}


def test_exhausted_pool_returns_503_with_retry_after(client, monkeypatch):
    def busy(*_args, **_kwargs):
        raise PoolTimeout("no connection available")

    monkeypatch.setattr(queries, "get_outcomes_by_source", busy)
    response = client.get("/api/outcomes-by-source")
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "2"
    assert response.json() == {"detail": "database is busy, retry shortly"}


def test_a_genuinely_exhausted_pool_returns_503(client, monkeypatch):
    monkeypatch.setenv("DB_POOL_MIN", "1")
    monkeypatch.setenv("DB_POOL_MAX", "1")
    monkeypatch.setenv("DB_POOL_TIMEOUT", "0.3")
    db.close_pool()
    try:
        with db.get_pool().connection():
            response = client.get("/api/filters")
        assert response.status_code == 503
    finally:
        db.close_pool()


def test_pool_can_be_closed_and_reopened(client):
    db.close_pool()
    assert client.get("/api/filters").status_code == 200
