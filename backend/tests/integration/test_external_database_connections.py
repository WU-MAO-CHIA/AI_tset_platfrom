import os

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url

from src.core.config import get_settings
from src.main import app
from src.models.db_connection import DBConnection
from src.services import db_connect_service
from src.services.db_connect_service import DBConnectionService


@pytest.mark.parametrize(("scheme", "port", "driver"), [
    ("postgresql", 5432, "postgresql+psycopg"),
    ("mysql", 3306, "mysql+pymysql"),
    ("mssql", 1433, "mssql+pyodbc"),
])
async def test_registered_external_connection_serves_queries_and_bound_dynamic_rows(
    isolated_app, admin_headers, monkeypatch, scheme, port, driver,
):
    settings = get_settings()
    target = f"{scheme}://db.example.test:{port}"
    monkeypatch.setattr(settings, "test_db_allowed_targets", target)
    calls = []

    def fake_rows(url, sql, parameters, max_rows, timeout):
        calls.append((url, sql, parameters, max_rows, timeout))
        return (["status"], [{"status": "approved"}])

    monkeypatch.setattr(db_connect_service, "external_rows", fake_rows)
    connection = f"{scheme}://reader:synthetic-password@db.example.test/qa"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        route = "/api/v1/db-connections"
        body = {"name": "QA DB", "connection_string": connection, "created_by": "admin"}
        assert (await client.post(route, headers=admin_headers, json={
            **body, "connection_string": connection + "?host=unapproved.example.test",
        })).status_code == 422
        created = await client.post(route, headers=admin_headers, json=body)
        assert created.status_code == 201, created.text
        assert "synthetic-password" not in created.text
        path = f"{route}/{created.json()['id']}"
        assert (await client.post(f"{path}/test", headers=admin_headers)).json()["success"]
        assert (await client.post(f"{path}/query", headers=admin_headers, json={"sql": "SELECT status FROM orders"})).status_code == 200
        blocked = await client.post(f"{path}/query", headers=admin_headers,
                                    json={"sql": "SELECT status INTO audit FROM orders"})
        assert blocked.status_code == 400

    async with isolated_app() as session:
        stored = await session.get(DBConnection, created.json()["id"])
        assert stored.connection_string.startswith("encrypted:v1:")
        assert "synthetic-password" not in stored.connection_string
        encoded = stored.connection_string
    values = await DBConnectionService().fetch_test_rows(encoded, "SELECT status FROM orders WHERE id = :id", 1, {"id": "SO-501"})
    assert values == {"columns": ["status"], "rows": [{"status": "approved"}]}
    assert len(calls) == 3
    assert all(call[0].drivername == driver and call[0].port == port for call in calls)
    assert calls[-1][2:4] == ({"id": "SO-501"}, 2)

    monkeypatch.setattr(settings, "test_db_allowed_targets", "")
    with pytest.raises(ValueError, match="target is not enabled"):
        await DBConnectionService().fetch_test_rows(encoded, "SELECT status FROM orders", 1)


@pytest.mark.parametrize(("scheme", "port"), [("postgresql", 5432), ("mysql", 3306), ("mssql", 1433)])
async def test_live_external_connector(monkeypatch, scheme, port):
    variable = f"AUTOTEST_QA_{scheme.upper()}_DSN"
    dsn = os.environ.get(variable)
    if not dsn:
        pytest.skip(f"{variable} is not set")
    url = make_url(dsn)
    assert url.host and url.get_backend_name() == scheme
    host = f"[{url.host}]" if ":" in url.host else url.host
    monkeypatch.setattr(get_settings(), "test_db_allowed_targets", f"{scheme}://{host}:{url.port or port}")
    result = await DBConnectionService().fetch_test_rows(
        db_connect_service.seal_db_connection(dsn), "SELECT :sample AS status", 1, {"sample": "verified"},
    )
    assert result == {"columns": ["status"], "rows": [{"status": "verified"}]}
