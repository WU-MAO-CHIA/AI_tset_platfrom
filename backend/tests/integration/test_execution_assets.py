import json
from io import BytesIO
from zipfile import ZipFile

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.core.config import get_settings
from src.execution.worker import run_execution
from src.main import app
from src.models.case_result import CaseResult
from src.models.checklist_item import ChecklistItem
from src.models.execution_record import ExecutionRecord
from src.models.robot_script import RobotScript
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist
from src.services.execution_service import ExecutionService


execute_all_cases = ExecutionService._execute_all_cases_bg


async def test_profile_snapshot_and_shared_resource_work_in_checklist_and_package(isolated_app, admin_headers, monkeypatch):
    code = (
        "*** Settings ***\nResource    ${CURDIR}/../resources/shared.resource\n"
        "*** Test Cases ***\nUse profile\n    Verify profile\n"
    )
    resource = (
        "*** Keywords ***\nVerify profile\n    Should Be Equal    ${HOST}    uat\n"
        "    Should Be Equal    ${GLOBAL_FLAG}    on\n    Should Be Equal    ${TOKEN}    sample-token\n"
    )
    async with isolated_app() as session:
        checklist = Checklist(name="Env profile", created_by="admin")
        case = Case(case_number="ENV-001", name="Validate profile", main_steps="Check", created_by="admin")
        session.add_all([checklist, case])
        await session.flush()
        session.add_all([
            ChecklistItem(checklist_id=checklist.id, test_case_id=case.id, position=0),
            RobotScript(test_case_id=case.id, rf_code=code),
        ])
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        profiles = "/api/v1/environment-profiles"
        common = {"name": "共同設定", "variables": {"GLOBAL_FLAG": {"value": "on"}, "HOST": {"value": "default"}}}
        assert (await client.post(profiles, headers=admin_headers, json=common)).status_code == 201
        monkeypatch.setattr(get_settings(), "test_global_profile", common["name"])
        uat = {"name": "UAT", "variables": {"HOST": {"value": "uat"}, "TOKEN": {"value": "sample-token", "secret": True}}}
        selected = await client.post(profiles, headers=admin_headers, json=uat)
        assert selected.status_code == 201, selected.text
        assert selected.json()["variables"]["TOKEN"] == {"secret": True, "value": None}
        assert "sample-token" not in (await client.get(profiles, headers=admin_headers)).text

        resource_path = "/api/v1/shared-resources/shared.resource"
        assert (await client.put(resource_path, headers=admin_headers, json={"content": resource})).status_code == 200
        checklist_path = f"/api/v1/checklists/{checklist.id}"
        queued = await client.post(f"{checklist_path}/execute", headers=admin_headers,
                                   json={"environment_profile_id": selected.json()["id"]})
        assert queued.status_code == 202, queued.text
        updated = {"name": "UAT", "variables": {"HOST": {"value": "new-uat"}, "TOKEN": {"secret": True}}}
        assert (await client.put(f"{profiles}/{selected.json()['id']}", headers=admin_headers, json=updated)).status_code == 200
        execution_id = queued.json()["execution_id"]

        package = await client.get(f"{checklist_path}/robot-package", headers=admin_headers)
        assert package.status_code == 200
        with ZipFile(BytesIO(package.content)) as archive:
            assert "resources/shared.resource" in archive.namelist()
            assert not json.loads(archive.read("manifest.json"))["external_imports"]

    async with isolated_app() as session:
        run = await session.get(ExecutionRecord, execution_id)
        serialized = json.dumps(run.params)
        assert run.params["environment_profile"]["name"] == "UAT"
        assert "sample-token" not in serialized

    monkeypatch.setattr(ExecutionService, "_execute_all_cases_bg", staticmethod(execute_all_cases))
    await run_execution(run)
    async with isolated_app() as session:
        result = await session.scalar(select(CaseResult).where(CaseResult.execution_id == execution_id))
        assert result.status == "passed", result.failure_message
