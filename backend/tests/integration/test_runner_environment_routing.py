"""spec 005：清單執行依案例的執行環境分組，送到不同的 runner（兩個真的 runner/agent.py）。"""

import importlib.util
import os
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.core.config import get_settings
from src.core.secret_box import encrypt_secret
from src.execution.worker import run_execution
from src.main import app
from src.models.case_result import CaseResult
from src.models.checklist_item import ChecklistItem
from src.models.db_connection import DBConnection
from src.models.execution_record import ExecutionRecord
from src.models.runner_environment import BUILTIN_ENVIRONMENT_ID, RunnerEnvironment
from src.models.robot_script import RobotScript
from src.models.test_case import TestCase
from src.models.test_checklist import TestChecklist
from src.services.execution_service import ExecutionService

# isolated_app 會把背景執行換成空函式，先保留真的實作
REAL_EXECUTE_ALL = ExecutionService._execute_all_cases_bg

AGENT_PATH = Path(__file__).resolve().parents[3] / "runner" / "agent.py"
PASS = "*** Test Cases ***\nT\n    Log    hi\n"


def _start_agent(token: str):
    spec = importlib.util.spec_from_file_location(f"runner_agent_{token[:4]}", AGENT_PATH)
    agent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent)
    calls: list[list[str]] = []
    real_run_job = agent.run_job

    def recording_run_job(job_spec, archive, run_as, output, control=None):
        calls.append(list(job_spec["tests"]))
        return real_run_job(job_spec, archive, run_as, output, control)

    agent.run_job = recording_run_job
    build_argv = agent.build_argv
    agent.build_argv = lambda spec: build_argv(spec, windows=False) if spec.get("tool") == "pabot" else build_argv(spec)
    agent.Handler.token = token
    agent.Handler.run_as = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), agent.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", calls


@pytest.fixture
def runners(monkeypatch):
    builtin_server, builtin_url, builtin_calls = _start_agent("a" * 40)
    other_server, other_url, other_calls = _start_agent("b" * 40)
    settings = get_settings()
    monkeypatch.setattr(settings, "execution_runner", "remote")
    monkeypatch.setattr(settings, "runner_url", builtin_url)
    monkeypatch.setattr(settings, "runner_token", "a" * 40)
    yield {"other_url": other_url, "builtin_calls": builtin_calls, "other_calls": other_calls}
    builtin_server.shutdown()
    other_server.shutdown()


async def _setup(maker, other_url, enabled=True):
    os.makedirs(get_settings().robot_scripts_dir, exist_ok=True)
    async with maker() as session:
        env = RunnerEnvironment(name="另一台", kind="linux", url=other_url,
                                token_encrypted=encrypt_secret("b" * 40), enabled=enabled)
        session.add(env)
        await session.flush()
        cases = []
        for number, env_id in (("R-001", BUILTIN_ENVIRONMENT_ID), ("R-002", env.id), ("R-003", BUILTIN_ENVIRONMENT_ID)):
            case = TestCase(case_number=number, name=number, main_steps="x", created_by="t", version=4,
                            runner_environment_id=env_id)
            session.add(case)
            cases.append(case)
            Path(get_settings().robot_scripts_dir, f"{number}.robot").write_text(PASS, encoding="utf-8")
        checklist = TestChecklist(name="CL", created_by="t")
        session.add(checklist)
        await session.flush()
        record = ExecutionRecord(execution_type="checklist", status="running", checklist_id=checklist.id)
        session.add(record)
        await session.commit()
        return env.id, [c.id for c in cases], record.id


async def _results(maker, execution_id):
    async with maker() as session:
        rows = (await session.execute(
            select(CaseResult).where(CaseResult.execution_id == execution_id).order_by(CaseResult.position)
        )).scalars().all()
        record = await session.get(ExecutionRecord, execution_id)
    return rows, record


async def test_cases_run_on_their_default_environment(isolated_app, runners):
    env_id, case_ids, execution_id = await _setup(isolated_app, runners["other_url"])

    await REAL_EXECUTE_ALL(execution_id, case_ids, 1)

    rows, record = await _results(isolated_app, execution_id)
    assert [r.test_case_id for r in rows] == case_ids  # 位置維持清單順序
    assert [r.status for r in rows] == ["passed"] * 3
    assert [r.runner_environment_name for r in rows] == ["預設容器", "另一台", "預設容器"]
    assert len(runners["builtin_calls"]) == 2 and len(runners["other_calls"]) == 1
    assert (record.status, record.passed_count, record.total_count) == ("completed", 3, 3)


async def test_override_sends_all_linux_cases_to_one_environment(isolated_app, runners):
    env_id, case_ids, execution_id = await _setup(isolated_app, runners["other_url"])

    await REAL_EXECUTE_ALL(execution_id, case_ids, 2, {"linux": env_id})

    rows, _ = await _results(isolated_app, execution_id)
    assert [r.status for r in rows] == ["passed"] * 3
    assert {r.runner_environment_id for r in rows} == {env_id}
    assert runners["builtin_calls"] == [] and len(runners["other_calls"]) == 1  # 一次 pabot


async def test_disabled_environment_marks_cases_as_error(isolated_app, runners):
    env_id, case_ids, execution_id = await _setup(isolated_app, runners["other_url"], enabled=False)

    await REAL_EXECUTE_ALL(execution_id, case_ids, 1)

    rows, record = await _results(isolated_app, execution_id)
    assert [r.status for r in rows] == ["passed", "error", "passed"]
    assert [r.case_version for r in rows] == [4, 4, 4]
    assert "已停用" in rows[1].failure_message
    assert runners["other_calls"] == []
    assert (record.status, record.failed_count, record.total_count) == ("failed", 1, 3)


@pytest.mark.parametrize(("erp_fails", "database_amount"), [(False, None), (True, None), (False, "99.0"), (False, "42")])
async def test_ordered_workflow_passes_output_from_web_to_windows_runner(
    isolated_app, runners, admin_headers, monkeypatch, tmp_path, erp_fails, database_amount,
):
    env_id, case_ids, original_id = await _setup(isolated_app, runners["other_url"])
    scripts = [
        "*** Settings ***\nLibrary    ${CURDIR}/../libs/WorkflowOutputLibrary.py\n"
        "*** Test Cases ***\nWeb\n    Set Workflow Output    ORDER_ID    SO-098\n",
        "*** Test Cases ***\nERP\n    Should Be Equal    ${ORDER_ID}    SO-098\n" + ("    Fail    Rejected\n" if erp_fails else ""),
        "*** Test Cases ***\nReview\n    Should Be Equal    ${ORDER_ID}    SO-098\n",
    ]
    reconciliation = None
    if database_amount is not None:
        with sqlite3.connect(tmp_path / "orders.db") as database:
            database.execute("CREATE TABLE orders (id TEXT, amount TEXT)")
            database.execute("INSERT INTO orders (id, amount) VALUES (?, ?)", ("SO-098", database_amount))
        database.close()
        scripts[0] += "    Set Workflow Output    WEB_AMOUNT    42.00\n"
    async with isolated_app() as session:
        environment = await session.get(RunnerEnvironment, env_id)
        environment.kind = "windows"
        original = await session.get(ExecutionRecord, original_id)
        checklist_id = original.checklist_id
        if database_amount is not None:
            db = DBConnection(name="交易資料庫", connection_string=f"sqlite:///{(tmp_path / 'orders.db').as_posix()}",
                              created_by="admin")
            session.add(db)
            await session.flush()
            reconciliation = {
                "lookup": {"connection_id": db.id, "sql": "SELECT amount FROM orders WHERE id = :id",
                           "bindings": {"id": "ORDER_ID"}},
                "checks": [{"label": "訂單金額", "left_variable": "WEB_AMOUNT", "right_source": "database",
                            "right_field": "amount", "compare_as": "number"}],
            }
        for position, (case_id, code) in enumerate(zip(case_ids, scripts)):
            session.add(ChecklistItem(checklist_id=checklist_id, test_case_id=case_id, position=position))
            session.add(RobotScript(test_case_id=case_id, rf_code=code))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/checklists/{checklist_id}"
        settings = {"enabled": True, "outputs": {case_ids[0]: ["ORDER_ID"]}}
        if reconciliation:
            settings["outputs"][case_ids[0]].append("WEB_AMOUNT")
            settings["reconciliation"] = reconciliation
        configured = await client.put(f"{path}/workflow", json=settings, headers=admin_headers)
        assert configured.json() == settings
        queued = await client.post(f"{path}/execute", json={"parallel_mode": True, "max_workers": 4}, headers=admin_headers)
        assert queued.status_code == 202, queued.text
        execution_id = queued.json()["execution_id"]
        disabled = await client.put(f"{path}/workflow", json={"enabled": False}, headers=admin_headers)
        assert disabled.status_code == 200

    async with isolated_app() as session:
        run = await session.get(ExecutionRecord, execution_id)
        assert (run.parallel_mode, run.max_workers) == (False, 1)
        assert run.params["workflow_outputs"] == settings["outputs"]
        assert run.params.get("workflow_reconciliation") == reconciliation

    monkeypatch.setattr(ExecutionService, "_execute_all_cases_bg", staticmethod(REAL_EXECUTE_ALL))
    await run_execution(run)
    rows, record = await _results(isolated_app, execution_id)
    assert [row.runner_environment_id for row in rows] == [BUILTIN_ENVIRONMENT_ID, env_id, BUILTIN_ENVIRONMENT_ID]
    assert [row.status for row in rows] == (["passed", "failed", "skipped"] if erp_fails else ["passed"] * 3)
    reconciliation_failed = database_amount == "99.0"
    assert record.status == ("failed" if erp_fails or reconciliation_failed else "completed")
    if reconciliation:
        assert record.reconciliation["status"] == ("failed" if reconciliation_failed else "passed")
        assert record.reconciliation["checks"] == [{
            "label": "訂單金額", "matched": not reconciliation_failed, "left": "42.00",
            "right": database_amount, "error": None,
        }]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(f"/api/v1/executions/{execution_id}", headers=admin_headers)
            assert response.json()["reconciliation"] == record.reconciliation
            report = await client.get(f"/api/v1/executions/{execution_id}/export", headers=admin_headers)
            assert "訂單金額" in report.text
    assert len(runners["other_calls"]) == 1
    assert len(runners["builtin_calls"]) == (1 if erp_fails else 2)
    report = Path(get_settings().execution_reports_dir) / execution_id / "R-001"
    assert (report / "report.html").is_file()
    assert not (report / "workflow_outputs.json").exists()
