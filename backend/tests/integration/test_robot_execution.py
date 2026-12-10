"""Integration tests for Robot Framework subprocess execution.
RED: Tests should fail until execution_service is fully implemented.

Note: These tests use simple RF .robot scripts that don't require Browser/Playwright.
They test the subprocess execution pattern and output.xml parsing.
"""

import os
import pytest
import tempfile
from pathlib import Path

from src.services.execution_service import ExecutionService


SIMPLE_PASS_ROBOT = """\
*** Settings ***
Library    BuiltIn

*** Test Cases ***
Simple Passing Test
    Log    This test passes
    Should Be Equal    1    1
"""

SIMPLE_FAIL_ROBOT = """\
*** Settings ***
Library    BuiltIn

*** Test Cases ***
Simple Failing Test
    Log    This test fails
    Should Be Equal    1    2
"""


@pytest.fixture
def tmp_robot_dir():
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


class TestRobotSubprocessExecution:
    async def test_run_passing_robot_returns_pass(self, tmp_robot_dir):
        robot_file = tmp_robot_dir / "pass_test.robot"
        robot_file.write_text(SIMPLE_PASS_ROBOT)
        output_xml = tmp_robot_dir / "output.xml"

        service = ExecutionService(None)
        result = await service._execute_robot_subprocess(
            robot_file=str(robot_file),
            output_xml=str(output_xml),
            timeout_sec=30,
        )
        assert result["status"] == "passed"
        assert output_xml.exists()

    async def test_run_failing_robot_returns_fail(self, tmp_robot_dir):
        robot_file = tmp_robot_dir / "fail_test.robot"
        robot_file.write_text(SIMPLE_FAIL_ROBOT)
        output_xml = tmp_robot_dir / "output.xml"

        service = ExecutionService(None)
        result = await service._execute_robot_subprocess(
            robot_file=str(robot_file),
            output_xml=str(output_xml),
            timeout_sec=30,
        )
        assert result["status"] == "failed"
        assert result["failure_message"] is not None

    async def test_parse_output_xml_after_execution(self, tmp_robot_dir):
        robot_file = tmp_robot_dir / "parse_test.robot"
        robot_file.write_text(SIMPLE_PASS_ROBOT)
        output_xml = tmp_robot_dir / "output.xml"

        service = ExecutionService(None)
        await service._execute_robot_subprocess(
            robot_file=str(robot_file),
            output_xml=str(output_xml),
            timeout_sec=30,
        )

        from src.services.report_service import ReportService
        report = ReportService()
        xml_content = output_xml.read_text(encoding="utf-8")
        parsed = report.parse_xml(xml_content)
        assert parsed["passed_count"] >= 1


class TestChecklistDBScriptAndVariableInjection:
    @pytest.mark.parametrize("max_workers", [1, 2])
    async def test_checklist_reads_db_script_and_injects_actual_values(self, isolated_app, max_workers):
        import json
        from sqlalchemy import select
        from src.core.config import get_settings
        from src.models.case_result import CaseResult
        from src.models.checklist_item import ChecklistItem
        from src.models.execution_record import ExecutionRecord
        from src.models.robot_script import RobotScript
        from src.models.test_case import TestCase
        from src.models.test_checklist import TestChecklist
        from src.models.test_data import TestData

        script = (
            "*** Settings ***\nLibrary    BuiltIn\n\n"
            "*** Variables ***\n${USERNAME}    placeholder\n\n"
            "*** Test Cases ***\nVerify Vars\n"
            "    Should Be Equal    ${USERNAME}    real_user\n"
            "    Should Be Equal    ${SECRET}    P@ss\\$\\#\\ \\ 1\n"
        )
        second_script = "*** Test Cases ***\nVerify Other Account\n    Should Be Equal    ${USERNAME}    second_user\n"

        async with isolated_app() as session:
            first = TestCase(case_number="DB-001", name="First Case", main_steps="1", created_by="admin", version=3)
            second = TestCase(case_number="DB-002", name="Second Case", main_steps="1", created_by="admin", version=2)
            missing = TestCase(case_number="DB-003", name="Missing Script", main_steps="1", created_by="admin")
            session.add_all([first, second, missing])
            await session.flush()

            session.add_all([
                RobotScript(test_case_id=first.id, rf_code=script),
                RobotScript(test_case_id=second.id, rf_code=second_script),
                TestData(test_case_id=first.id, field_name="帳號", rf_variable="${USERNAME}", field_value="default_u", row_index=0),
                TestData(test_case_id=first.id, field_name="SECRET", rf_variable="${SECRET}", field_value="P@ss$#  1", row_index=1),
                TestData(test_case_id=second.id, field_name="USERNAME", field_value="second_user"),
            ])
            cl = TestChecklist(name="DB Vars CL", created_by="admin")
            session.add(cl)
            await session.flush()
            session.add_all([
                ChecklistItem(checklist_id=cl.id, test_case_id=first.id, position=0, actual_values=json.dumps({"帳號": "real_user"})),
                ChecklistItem(checklist_id=cl.id, test_case_id=second.id, position=1),
                ChecklistItem(checklist_id=cl.id, test_case_id=missing.id, position=2),
            ])
            record = ExecutionRecord(
                checklist_id=cl.id, execution_type="checklist", status="running",
                parallel_mode=max_workers > 1, max_workers=max_workers,
            )
            session.add(record)
            await session.commit()
            case_ids = [first.id, second.id, missing.id]
            execution_id = record.id

        await _REAL_EXECUTE_ALL(execution_id, case_ids, max_workers)

        async with isolated_app() as session:
            rows = (await session.execute(
                select(CaseResult).where(CaseResult.execution_id == execution_id).order_by(CaseResult.position)
            )).scalars().all()
            assert [(r.test_case_id, r.status, r.case_version) for r in rows] == [
                (case_ids[0], "passed", 3),
                (case_ids[1], "passed", 2),
                (case_ids[2], "skipped", 1),
            ]
            record = await session.get(ExecutionRecord, execution_id)
            assert (record.status, record.passed_count, record.failed_count) == ("failed", 2, 1)

        case_report = Path(get_settings().execution_reports_dir) / execution_id / "DB-001"
        assert (case_report / "report.html").is_file()
        assert (case_report / "robot_scripts" / "test.robot").read_text(encoding="utf-8") == script
        assert not (case_report / "case_variables.json").exists()


async def test_trial_run_reads_case_defaults_and_exports_screenshot(isolated_app, admin_headers):
    import base64
    import httpx
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from src.main import app
    from src.models.case_result import CaseResult
    from src.models.execution_record import ExecutionRecord
    from src.models.test_case import TestCase
    from src.models.test_data import TestData

    async with isolated_app() as session:
        case = TestCase(case_number="TR-001", name="Trial Data", main_steps="1", created_by="admin")
        session.add(case)
        await session.flush()
        session.add(TestData(test_case_id=case.id, field_name="測資", rf_variable="${VALUE}", field_value="${LITERAL}"))
        record = ExecutionRecord(source_case_id=case.id, execution_type="trial_run", status="running")
        session.add(record)
        await session.commit()
        case_id, execution_id = case.id, record.id

    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aLTsAAAAASUVORK5CYII="
    code = (
        "*** Settings ***\nLibrary    OperatingSystem\n"
        "*** Test Cases ***\nVerify Literal\n"
        "    Should Be Equal    ${VALUE}    \\${LITERAL}\n"
        f"    ${{image}}=    Evaluate    base64.b64decode('{png}')    modules=base64\n"
        "    Create Binary File    ${OUTPUT DIR}/測試 #1.png    ${image}\n"
    )
    await _REAL_EXECUTE_TRIAL(execution_id, case_id, rf_code=code)

    async with isolated_app() as session:
        record = await session.get(ExecutionRecord, execution_id)
        assert (record.status, record.passed_count) == ("completed", 1)
        result = (await session.execute(
            select(CaseResult).options(selectinload(CaseResult.media)).where(CaseResult.execution_id == execution_id)
        )).scalar_one()
        assert len(result.media) == 1 and result.media[0].media_type == "screenshot"

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        results = await client.get(f"/api/v1/executions/{execution_id}/results", headers=admin_headers)
        media_path = results.json()["items"][0]["media"][0]["file_path"]
        image = await client.get(f"/api/v1/{media_path}", headers=admin_headers)
        assert image.content == base64.b64decode(png)
        report = await client.get(f"/api/v1/executions/{execution_id}/export", headers=admin_headers)
        assert report.status_code == 200
        assert f'data:image/png;base64,{png}' in report.text
        assert f'/api/v1/{media_path}' not in report.text


# isolated_app 預設替換背景執行，這兩個參照保留真正的執行入口。
_REAL_EXECUTE_ALL = ExecutionService._execute_all_cases_bg
_REAL_EXECUTE_TRIAL = ExecutionService._execute_trial_bg
