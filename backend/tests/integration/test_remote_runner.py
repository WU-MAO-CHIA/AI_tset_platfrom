"""EXECUTION_RUNNER=remote：試跑與 pabot 交給 runner/agent.py 執行，結果解回本機工作目錄。"""
import importlib.util
import os
import threading
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from src.core.config import get_settings
from src.execution import runner_client
from src.services.execution_service import ExecutionService, _run_robot_job

TOKEN = "r" * 40
AGENT_PATH = Path(__file__).resolve().parents[3] / "runner" / "agent.py"


@pytest.fixture
def runner(monkeypatch):
    spec = importlib.util.spec_from_file_location("runner_agent", AGENT_PATH)
    agent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent)
    agent.Handler.token = TOKEN
    agent.Handler.run_as = ""
    server = ThreadingHTTPServer(("127.0.0.1", 0), agent.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = get_settings()
    monkeypatch.setattr(settings, "execution_runner", "remote")
    monkeypatch.setattr(settings, "runner_url", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setattr(settings, "runner_token", TOKEN)
    yield agent
    server.shutdown()


async def test_trial_run_executes_on_runner(runner, tmp_path):
    code = (
        "*** Variables ***\n${VALUE}    old\n"
        "*** Test Cases ***\nRemote\n"
        "    Should Be Equal    %{AUTOTEST_API_URL}    " + get_settings().internal_api_url + "\n"
        "    Should Be Equal    ${VALUE}    測資\n"
    )
    report = tmp_path / "report"
    result = await ExecutionService._run_single_case_with_timeout(
        "case-1", code, 60, report_dest=str(report), variables={"VALUE": "測資"},
    )
    assert result["status"] == "passed", result
    assert (report / "log.html").exists() and (report / "output.xml").exists()
    assert not (report / runner.CASE_VARIABLE_FILE).exists()


async def test_runner_without_variable_support_does_not_receive_job(runner, monkeypatch):
    requests = []

    def legacy_health(handler):
        handler._reply(200, b'{"status":"ok","authorized":true}')

    def record_job_request(handler):
        requests.append(handler.path)
        handler._error(400, "job should not have been sent")

    monkeypatch.setattr(runner.Handler, "do_GET", legacy_health)
    monkeypatch.setattr(runner.Handler, "do_POST", record_job_request)
    code = "*** Test Cases ***\nKeep Defaults\n    Pass\n"
    result = await ExecutionService._run_single_case_with_timeout(
        "case-1", code, 60, variables={"VALUE": "new"},
    )
    assert result["status"] == "error"
    assert "變數檔" in result["failure_message"]
    assert requests == []


async def test_cancelling_backend_task_stops_remote_process(runner):
    import asyncio

    code = "*** Test Cases ***\nLong Job\n    Sleep    60s\n"
    task = asyncio.create_task(ExecutionService._run_single_case_with_timeout("case-1", code, 70))

    async def wait_until_running():
        while True:
            with runner._active_lock:
                if any(control.process is not None for control in runner._job_controls.values()):
                    return
            await asyncio.sleep(0.02)

    try:
        await asyncio.wait_for(wait_until_running(), timeout=10)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    async def wait_until_free():
        while runner._active_jobs:
            await asyncio.sleep(0.02)

    await asyncio.wait_for(wait_until_free(), timeout=10)


async def test_pabot_job_executes_on_runner(runner, tmp_path, monkeypatch):
    # 此情境模擬 Linux Runner，即使測試本身在 Windows 主機上執行。
    build_argv = runner.build_argv
    monkeypatch.setattr(runner, "build_argv", lambda spec: build_argv(spec, windows=False))
    (tmp_path / "robot_scripts").mkdir()
    (tmp_path / "results").mkdir()
    for name in ("A-001", "B-002"):
        (tmp_path / "robot_scripts" / f"{name}.robot").write_text("*** Test Cases ***\nT\n    Log    hi\n")
    job = await _run_robot_job(str(tmp_path), "pabot",
                               ["robot_scripts/A-001.robot", "robot_scripts/B-002.robot"], "results", 120, processes=2)
    assert not job["timed_out"]
    assert (tmp_path / "results" / "output.xml").exists()


async def test_secrets_are_not_sent_to_runner(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("RUNNER_TOKEN", TOKEN)
    code = ("*** Test Cases ***\nNo Secrets\n    Should Be Equal    %{ANTHROPIC_API_KEY=none}    none\n"
            "    Should Be Equal    %{RUNNER_TOKEN=none}    none\n")
    result = await ExecutionService._run_single_case_with_timeout("case-1", code, 60)
    assert result["status"] == "passed", result


async def test_unreachable_runner_reports_error(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "execution_runner", "remote")
    monkeypatch.setattr(settings, "runner_url", "http://127.0.0.1:1")
    result = await ExecutionService._run_single_case_with_timeout("case-1", "*** Test Cases ***\nT\n    Log    x\n", 30)
    assert result["status"] == "error"
    assert "runner" in result["failure_message"]


def test_extract_ignores_paths_outside_workdir(tmp_path):
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../escape.txt", "x")
        zf.writestr("/abs.txt", "x")
        zf.writestr("ok/output.xml", "<robot/>")
    work = tmp_path / "work"
    work.mkdir()
    runner_client._extract(buf, str(work))
    assert (work / "ok" / "output.xml").exists()
    assert not (tmp_path / "escape.txt").exists()
    assert not os.path.exists("/abs.txt")


async def test_busy_runner_is_retried_until_free(runner, tmp_path, monkeypatch):
    # Windows runner 一次只跑一個工作：忙碌時回 409，後端稍後重送
    monkeypatch.setattr(runner_client, "BUSY_RETRY_SEC", 0.1)
    monkeypatch.setattr(runner.Handler, "exclusive", True)
    runner._active_jobs = 1

    def _free():
        runner._active_jobs = 0

    threading.Timer(0.5, _free).start()
    result = await ExecutionService._run_single_case_with_timeout("case-1", "*** Test Cases ***\nT\n    Log    x\n", 60)
    assert result["status"] == "passed", result


async def test_busy_runner_gives_up_after_wait(runner, monkeypatch):
    monkeypatch.setattr(runner_client, "BUSY_RETRY_SEC", 0.1)
    monkeypatch.setattr(runner_client, "BUSY_WAIT_SEC", 0.3)
    monkeypatch.setattr(runner.Handler, "exclusive", True)
    runner._active_jobs = 1
    result = await ExecutionService._run_single_case_with_timeout("case-1", "*** Test Cases ***\nT\n    Log    x\n", 30)
    runner._active_jobs = 0
    assert result["status"] == "error"
    assert "忙碌" in result["failure_message"]
