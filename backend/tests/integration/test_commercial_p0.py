import asyncio
import sqlite3

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from src.core.config import get_settings
from src.models.case_result import CaseResult
from src.models.checklist_item import ChecklistItem
from src.models.db_connection import DBConnection
from src.models.execution_record import ExecutionRecord
from src.models.notification_delivery import NotificationDelivery
from src.models.robot_script import RobotScript
from src.models.test_case import TestCase as Case
from src.models.test_checklist import TestChecklist as Checklist
from src.repositories.execution_repo import ExecutionRepository
from src.services.deployment_readiness import run_deployment_smoke
from src.services.execution_service import ExecutionService
from src.services.notification_service import deliver_notifications
from src.services.runner_environment_service import BUILTIN_TARGET


execute_all_cases = ExecutionService._execute_all_cases_bg


async def test_deployment_smoke_checks_a_reachable_endpoint_from_robot(tmp_path, monkeypatch):
    async def close_connection(_reader, writer):
        writer.close()
        await writer.wait_closed()

    settings = get_settings()
    monkeypatch.setattr(settings, "execution_runner", "local")
    monkeypatch.setattr(settings, "execution_reports_dir", str(tmp_path))
    server = await asyncio.start_server(close_connection, "127.0.0.1", 0)
    async with server:
        target_port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(settings, "deployment_smoke_url", f"http://127.0.0.1:{target_port}/")
        result = await run_deployment_smoke(BUILTIN_TARGET)
    assert result["runner_compatible"]
    assert result["reports_writable"]
    assert result["smoke_status"] == "passed"


async def test_db_data_source_runs_and_reports_each_selected_row(isolated_app, tmp_path):
    external_db = tmp_path / "data-source.sqlite3"
    with sqlite3.connect(external_db) as connection:
        connection.execute("CREATE TABLE inputs (label TEXT, expected TEXT)")
        connection.executemany("INSERT INTO inputs VALUES (?, ?)", [("same", "same"), ("a", "b")])
    connection.close()

    async with isolated_app() as session:
        source = DBConnection(name="Data source", created_by="admin", connection_string=f"sqlite:///{external_db.as_posix()}")
        checklist = Checklist(name="DDT", created_by="admin")
        session.add_all([source, checklist])
        await session.flush()

        case = Case(case_number="DDT-001", name="Read rows", main_steps="Compare values", created_by="admin",
                    db_test_data={"connection_id": source.id, "sql": "SELECT label, expected FROM inputs ORDER BY rowid",
                                  "column_variables": {"label": "ACTUAL", "expected": "EXPECTED"}, "row_limit": 2})
        session.add(case)
        await session.flush()
        session.add_all([
            RobotScript(test_case_id=case.id, rf_code=(
                "*** Test Cases ***\nCheck database row\n    Should Be Equal    ${ACTUAL}    ${EXPECTED}\n"
            )),
            ChecklistItem(checklist_id=checklist.id, test_case_id=case.id, position=0),
        ])
        run = ExecutionRecord(checklist_id=checklist.id, status="running")
        session.add(run)
        await session.commit()

    await execute_all_cases(run.id, [case.id], 1)

    async with isolated_app() as session:
        result = await session.scalar(select(CaseResult).where(CaseResult.execution_id == run.id))
        assert result.status == "failed"
        assert [(row["row_number"], row["status"], row["report_path"]) for row in result.data_iterations] == [
            (1, "passed", "DDT-001/row-1/report.html"),
            (2, "failed", "DDT-001/row-2/report.html"),
        ]
        stored = await session.get(ExecutionRecord, run.id)
        assert (stored.passed_count, stored.failed_count, stored.total_count) == (0, 1, 1)


async def test_notification_retries_a_failed_webhook_with_same_event_id(isolated_app, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "notification_webhook_url", SecretStr("https://webhook.example.test/events"))
    monkeypatch.setattr(settings, "notification_webhook_secret", SecretStr("test-key"))
    monkeypatch.setattr(settings, "notification_public_base_url", "https://platform.example.test")
    monkeypatch.setattr(settings, "notification_execution_template", "CI $status $passed/$total")

    async with isolated_app() as session:
        checklist = Checklist(name="Nightly", created_by="admin")
        session.add(checklist)
        await session.flush()
        record = await ExecutionRepository(session).create_for_checklist(checklist.id, False, 1)
        await ExecutionRepository(session).update(record.id, status="failed", failed_count=1, total_count=1)
        await session.commit()

    requests = []

    def receiver(request):
        requests.append(request)
        return httpx.Response(503 if len(requests) == 1 else 200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receiver)) as client:
        await deliver_notifications(client)
        await deliver_notifications(client)
        assert len(requests) == 1
        async with isolated_app() as session:
            delivery = await session.scalar(select(NotificationDelivery))
            assert (delivery.status, delivery.attempts) == ("pending", 1)
            assert delivery.payload["report_url"] == f"https://platform.example.test/results/{record.id}"
            assert delivery.payload["message"] == "CI failed 0/1"
            delivery.next_attempt_at = delivery.created_at
            await session.commit()
        await deliver_notifications(client)

    assert len(requests) == 2
    assert requests[0].headers["Idempotency-Key"] == requests[1].headers["Idempotency-Key"]
    assert requests[0].headers["X-Autotest-Signature"] == requests[1].headers["X-Autotest-Signature"]
    async with isolated_app() as session:
        delivery = await session.scalar(select(NotificationDelivery))
        assert (delivery.status, delivery.attempts, delivery.last_error) == ("sent", 2, None)
