"""Real RF processes, a local HTTP service and a disposable external SQLite file."""
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock
from zipfile import ZipFile

import pytest

from src.core.config import get_settings
from src.services.ai_service import AIService
from src.services.execution_service import ExecutionService, _build_robot_env
from src.services.robot_package import PackageCase, RobotPackage

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "cross_system.robot"
CODE = """*** Settings ***
Resource    ${CURDIR}/../libs/CrossSystem.resource
*** Test Cases ***
Order
    ${api}=    Get API Field    ${BASE_URL}/orders/0007    amount
    ${db}=    Query Test Value    SELECT amount FROM orders WHERE id = ?    0007
    Check Cross System Value    125    ${api}    ${db}
"""


@pytest.fixture
def orders(tmp_path, monkeypatch):
    db = tmp_path / "private test#1.sqlite"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE orders(id TEXT, amount INTEGER)")
        conn.execute("INSERT INTO orders VALUES ('0007', 125)")
        conn.commit()
    monkeypatch.setenv("AUTOTEST_RF_SQLITE_PATH", str(db))
    monkeypatch.setattr(get_settings(), "execution_runner", "local")
    monkeypatch.setattr(get_settings(), "robot_run_as_user", "")
    return db


@pytest.fixture
def portal():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                body = b'<span id="order-id">0007</span><span id="amount">125</span>'
                mime = "text/html"
            elif self.path == "/orders/0007":
                body, mime = b'{"amount":125}', "application/json"
            elif self.path == "/health":
                body, mime = b'{"environment":"qa","status":"ok"}', "application/json"
            elif self.path == "/payments/0007":
                body, mime = b'{"status":"settled"}', "application/json"
            elif self.path == "/inventory/0007":
                body, mime = b'{"quantity":8}', "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("name,variables,expected", [
    ("health", {"EXPECTED_ENV": "qa"}, "passed"),
    ("health", {"EXPECTED_ENV": "prod"}, "failed"),
    ("payment", {"PAYMENT_ID": "0007", "EXPECTED_STATUS": "settled"}, "passed"),
    ("stock", {"SKU": "0007"}, "passed"),
])
async def test_acceptance_templates(isolated_app, orders, portal, tmp_path, name, variables, expected):
    with closing(sqlite3.connect(orders)) as conn:
        conn.execute("CREATE TABLE inventory(sku TEXT, quantity INTEGER)")
        conn.execute("INSERT INTO inventory VALUES ('0007', 8)")
        conn.commit()
    template = EXAMPLE.parents[2] / "frontend" / "src" / "templates" / f"{name}.robot"
    code = template.read_text(encoding="utf-8")
    result = await ExecutionService._run_single_case_with_timeout(
        name, code, 30, report_dest=str(tmp_path / "report"), variables={"BASE_URL": portal, **variables},
    )
    assert result["status"] == expected, result
    if expected == "failed":
        assert "受測環境不符" in result["failure_message"]
    case = PackageCase("RF-002", name, 1, "web", code, tuple(variables))
    with ZipFile(BytesIO(RobotPackage(tmp_path / "scripts").build("Checks", [case]))) as archive:
        assert "libs/Acceptance.resource" in archive.namelist()
        assert "libs/CrossSystem.resource" in archive.namelist()
        assert not json.loads(archive.read("manifest.json"))["external_imports"]


@pytest.mark.parametrize("mismatch", [False, True])
async def test_real_comparison(isolated_app, orders, portal, tmp_path, mismatch):
    if mismatch:
        with closing(sqlite3.connect(orders)) as conn:
            conn.execute("UPDATE orders SET amount = 999")
            conn.commit()
    variables = {"BASE_URL": portal}
    code = CODE
    # Set this after rfbrowser init to include the real web step in the same test.
    if browser := os.getenv("RF_E2E_CHROMIUM"):
        code = EXAMPLE.read_text(encoding="utf-8")
        variables["CHROMIUM"] = browser
    # Stub only the model response. Exercise the chat parser and real RF execution together.
    provider = AsyncMock()
    provider.complete_with_messages.return_value = f"---MESSAGE---\n比對訂單金額\n---RF_CODE---\n{code}\n---END---"
    chat = await AIService(provider=provider).chat_and_generate_rf([], "以訂單編號查詢 API 和 SQL", "test")
    assert orders.name not in str(provider.complete_with_messages.await_args)
    assert chat["rf_code"] == code.strip()
    dest = tmp_path / "reports"
    result = await ExecutionService._run_single_case_with_timeout(
        "sample", chat["rf_code"], 45, report_dest=str(dest), variables=variables,
    )
    assert result["status"] == ("failed" if mismatch else "passed"), result
    if mismatch:
        assert "資料庫與畫面值不一致" in result["failure_message"]
    xml = (dest / "output.xml").read_text(encoding="utf-8")
    assert "Get API Field" in xml and "Query Test Value" in xml
    assert orders.name not in xml and orders.as_uri() not in xml
    assert "AUTOTEST_RF_SQLITE_PATH" not in _build_robot_env(remote=True)


def test_safe_sql_binding_and_missing_database(orders, monkeypatch):
    from libs.ReadOnlySQLite import ReadOnlySQLite

    query = ReadOnlySQLite().query_test_value
    assert query("SELECT ?", "x' OR 1=1 --") == "x' OR 1=1 --"
    for sql in ("DELETE FROM orders", "SELECT 1; DELETE FROM orders",
                "SELECT 1,2", "SELECT 1 UNION ALL SELECT 2", "SELECT 1 WHERE 0"):
        with pytest.raises(ValueError):
            query(sql)
    assert query("SELECT count(*) FROM orders") == 1
    monkeypatch.delenv("AUTOTEST_RF_SQLITE_PATH")
    with pytest.raises(ValueError, match="AUTOTEST_RF_SQLITE_PATH"):
        query("SELECT 1")


def test_package_includes_libraries_but_no_db(orders, tmp_path, portal):
    browser = os.getenv("RF_E2E_CHROMIUM")
    code = EXAMPLE.read_text(encoding="utf-8") if browser else CODE
    case = PackageCase("RF-001", "Check", 1, "web", code, ())
    package = tmp_path / "export"
    with ZipFile(BytesIO(RobotPackage(tmp_path / "scripts").build("Checks", [case]))) as archive:
        assert {"libs/CrossSystem.resource", "libs/ReadOnlySQLite.py"} <= set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
        assert not manifest["external_imports"]
        deps = archive.read("requirements-web.txt").decode()
        assert "robotframework-requests==" in deps and "robotframework-databaselibrary==" in deps
        for name in archive.namelist():
            assert orders.name not in name and str(orders).encode() not in archive.read(name)
        archive.extractall(package)
    command = [sys.executable, "-m", "robot", "--variable", f"BASE_URL:{portal}"]
    if browser:
        command += ["--variable", f"CHROMIUM:{browser}"]
    result = subprocess.run(
        [*command, manifest["cases"][0]["script"]], cwd=package, env=_build_robot_env(),
        capture_output=True, timeout=45,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert orders.name not in (package / "output.xml").read_text(encoding="utf-8")
