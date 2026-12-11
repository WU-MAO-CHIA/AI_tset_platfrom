from xml.etree import ElementTree as ET

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.main import app
from src.models.case_result import CaseResult
from src.models.checklist_item import ChecklistItem
from src.models.ci_token import CIToken
from src.models.execution_record import ExecutionRecord
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist


async def test_ci_token_only_triggers_scoped_checklist_and_reads_its_junit(isolated_app, admin_headers):
    async with isolated_app() as session:
        checklist = Checklist(name="Regression", created_by="admin")
        case = Case(case_number="CI-001", name="Order < approval", main_steps="Check", created_by="admin")
        session.add_all([checklist, case])
        await session.flush()
        session.add(ChecklistItem(checklist_id=checklist.id, test_case_id=case.id, position=0))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        token_route = "/api/v1/admin/ci-tokens"
        created = await client.post(token_route, headers=admin_headers, json={"name": "PR gate", "checklist_id": checklist.id})
        assert created.status_code == 201
        assert created.headers["Cache-Control"] == "no-store"
        token = created.json()
        secret = token["token"]
        ci_headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "pr-41:job-1"}
        listed = await client.get(token_route, headers=admin_headers)
        assert "token" not in listed.json()["items"][0]
        assert (await client.get(token_route, headers=ci_headers)).status_code == 401
        blocked = await client.post("/api/v1/ci/checklists/other/executions", headers=ci_headers, json={})
        assert blocked.status_code == 403

        trigger = f"/api/v1/ci/checklists/{checklist.id}/executions"
        queued = await client.post(trigger, headers=ci_headers, json={})
        assert queued.status_code == 202, queued.text
        execution_id = queued.json()["execution_id"]
        retried = await client.post(trigger, headers=ci_headers, json={})
        assert retried.json()["execution_id"] == execution_id
        status_url = f"/api/v1/ci/executions/{execution_id}"
        junit_url = f"{status_url}/junit.xml"
        assert (await client.get(junit_url, headers=ci_headers)).status_code == 409
        assert (await client.get(status_url, headers=admin_headers)).status_code == 401

        async with isolated_app() as session:
            stored_token = await session.get(CIToken, token["id"])
            assert stored_token.token_hash != secret
            assert len((await session.scalars(select(ExecutionRecord))).all()) == 1
            record = await session.get(ExecutionRecord, execution_id)
            record.status = "failed"
            record.failed_count = 1
            session.add(CaseResult(execution_id=execution_id, test_case_id=case.id, status="failed",
                                   failure_message="sensitive test data", elapsed_ms=1234))
            await session.commit()

        summary = await client.get(status_url, headers=ci_headers)
        assert summary.json()["terminal"] and summary.json()["failed"] == 1
        junit = await client.get(junit_url, headers=ci_headers)
        assert junit.status_code == 200
        suite = ET.fromstring(junit.content)
        assert suite.attrib["failures"] == "1"
        assert suite.find("testcase").attrib["name"] == "CI-001 Order < approval"
        assert b"sensitive test data" not in junit.content

        assert (await client.delete(f"{token_route}/{token['id']}", headers=admin_headers)).status_code == 204
        assert (await client.get(junit_url, headers=ci_headers)).status_code == 401
