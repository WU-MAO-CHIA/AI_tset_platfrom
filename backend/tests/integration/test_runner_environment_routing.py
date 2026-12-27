"""spec 005：清單執行依案例的執行環境分組，送到不同的 runner（兩個真的 runner/agent.py）。"""

import importlib.util
import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.core.config import get_settings
from src.core.secret_box import encrypt_secret
from src.execution.events import fetch_events_after
from src.execution.worker import run_execution
from src.main import app
from src.models.case_result import CaseResult
from src.models.checklist_item import ChecklistItem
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


def _start_agent(token: str, start_runner_server):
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
    return start_runner_server(agent.Handler), calls


@pytest.fixture
def isolated_db_url(tmp_path):
    # 各環境會並行寫入案例結果和進度事件，不能共用記憶體 SQLite 的單一連線。
    return f"sqlite+aiosqlite:///{tmp_path / 'routing.db'}"


@pytest.fixture
def runners(monkeypatch, start_runner_server):
    builtin_url, builtin_calls = _start_agent("a" * 40, start_runner_server)
    other_url, other_calls = _start_agent("b" * 40, start_runner_server)
    settings = get_settings()
    monkeypatch.setattr(settings, "execution_runner", "remote")
    monkeypatch.setattr(settings, "runner_url", builtin_url)
    monkeypatch.setattr(settings, "runner_token", "a" * 40)
    return {"other_url": other_url, "builtin_calls": builtin_calls, "other_calls": other_calls}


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
    async with isolated_app() as session:
        events = await fetch_events_after(session, execution_id, 0)
    completed = [e.payload["case_id"] for e in events if e.event == "case_completed"]
    assert sorted(completed) == sorted(case_ids)
    assert events[-1].event == "execution_completed"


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


@pytest.mark.parametrize("erp_fails", [False, True])
async def test_ordered_workflow_passes_output_from_web_to_windows_runner(
    isolated_app, runners, admin_headers, monkeypatch, erp_fails,
):
    env_id, case_ids, original_id = await _setup(isolated_app, runners["other_url"])
    scripts = [
        "*** Settings ***\nLibrary    ${CURDIR}/../libs/WorkflowOutputLibrary.py\n"
        "*** Test Cases ***\nWeb\n    Set Workflow Output    ORDER_ID    SO-098\n",
        "*** Test Cases ***\nERP\n    Should Be Equal    ${ORDER_ID}    SO-098\n" + ("    Fail    Rejected\n" if erp_fails else ""),
        "*** Test Cases ***\nReview\n    Should Be Equal    ${ORDER_ID}    SO-098\n",
    ]
    async with isolated_app() as session:
        environment = await session.get(RunnerEnvironment, env_id)
        environment.kind = "windows"
        original = await session.get(ExecutionRecord, original_id)
        checklist_id = original.checklist_id
        for position, (case_id, code) in enumerate(zip(case_ids, scripts)):
            session.add(ChecklistItem(checklist_id=checklist_id, test_case_id=case_id, position=position))
            session.add(RobotScript(test_case_id=case_id, rf_code=code))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/checklists/{checklist_id}"
        settings = {"enabled": True, "outputs": {case_ids[0]: ["ORDER_ID"]}}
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

    monkeypatch.setattr(ExecutionService, "_execute_all_cases_bg", staticmethod(REAL_EXECUTE_ALL))
    await run_execution(run)
    rows, record = await _results(isolated_app, execution_id)
    assert [row.runner_environment_id for row in rows] == [BUILTIN_ENVIRONMENT_ID, env_id, BUILTIN_ENVIRONMENT_ID]
    assert [row.status for row in rows] == (["passed", "failed", "skipped"] if erp_fails else ["passed"] * 3)
    assert record.status == ("failed" if erp_fails else "completed")
    assert len(runners["other_calls"]) == 1
    assert len(runners["builtin_calls"]) == (1 if erp_fails else 2)
    report = Path(get_settings().execution_reports_dir) / execution_id / "R-001"
    assert (report / "report.html").is_file()
    assert not (report / "workflow_outputs.json").exists()
