import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from threading import Thread

import pytest
from httpx import ASGITransport, AsyncClient
from robot.api import get_model
from sqlalchemy import select

from src.core.config import get_settings
from src.core.secret_box import encrypt_secret
from src.main import app
from src.models.robot_script import RobotScript
from src.models.runner_environment import BUILTIN_ENVIRONMENT_ID, RunnerEnvironment
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist
from src.models.test_data import TestData as CaseData
from src.services.execution_service import ExecutionService


PREFIX = "/api/v1/checklist-templates"


@pytest.mark.asyncio
async def test_order_erp_template_instantiates_an_ordered_workflow(isolated_app, admin_headers):
    async with isolated_app() as session:
        windows = RunnerEnvironment(
            name="ERP QA Desktop", kind="windows", url="http://runner.example.test",
            token_encrypted=encrypt_secret("test-runner-token"),
        )
        session.add(windows)
        await session.commit()
        windows_id = windows.id

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        catalog = (await client.get(PREFIX, headers=admin_headers)).json()
        assert {item["id"] for item in catalog["items"]} == {"order-erp", "auth-fixtures"}
        body = {"name": "ERP acceptance", "linux_environment_id": BUILTIN_ENVIRONMENT_ID}
        route = f"{PREFIX}/order-erp/instantiate"
        assert (await client.post(route, json=body, headers=admin_headers)).status_code == 422
        async with isolated_app() as session:
            assert await session.scalar(select(Case.id)) is None

        response = await client.post(route, json={**body, "windows_environment_id": windows_id}, headers=admin_headers)
        assert response.status_code == 201, response.text
        created = response.json()

    first, second, third = created["case_ids"]
    async with isolated_app() as session:
        checklist = await session.get(Checklist, created["id"])
        assert checklist.workflow_outputs == {first: ["ORDER_ID"], second: ["ERP_STATE"], third: ["WEB_STATE"]}
        assert checklist.workflow_reconciliation["checks"][0]["right_field"] == "WEB_STATE"
        for case_id, environment, expected_keyword in (
            (first, BUILTIN_ENVIRONMENT_ID, "New Page"),
            (second, windows_id, "Launch Application"),
            (third, BUILTIN_ENVIRONMENT_ID, "Get Text"),
        ):
            case = await session.get(Case, case_id)
            assert case.runner_environment_id == environment
            code = await session.scalar(select(RobotScript.rf_code).where(RobotScript.test_case_id == case_id))
            model = get_model(StringIO(code))
            assert not model.errors
            assert expected_keyword in code
            assert await session.scalar(select(CaseData.rf_variable).where(CaseData.test_case_id == case_id).limit(1))


@pytest.mark.asyncio
async def test_auth_template_runs_all_scenarios_against_test_fixture(isolated_app, admin_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "execution_runner", "local")
    observed = []
    expected = {"success": "verified", "invalid": "rejected", "expired": "expired", "locked": "locked"}

    class FixtureHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            scenario = json.loads(self.rfile.read(size))["scenario"]
            observed.append(scenario)
            result = json.dumps({"status": expected[scenario]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            f"{PREFIX}/auth-fixtures/instantiate", json={"name": "Auth QA"}, headers=admin_headers,
        )
    assert response.status_code == 201, response.text
    (case_id,) = response.json()["case_ids"]
    async with isolated_app() as session:
        code = await session.scalar(select(RobotScript.rf_code).where(RobotScript.test_case_id == case_id))

    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = await ExecutionService._run_single_case_with_timeout(
                case_id, code, 30, variables={"AUTH_TEST_ENDPOINT": f"http://127.0.0.1:{server.server_port}/fixture"},
            )
        finally:
            server.shutdown()
            thread.join()
    assert result["status"] == "passed", result
    assert observed == list(expected)
