import asyncio
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Optional

from robot.utils import normalize

from src.models.execution_media import ExecutionMedia
from src.repositories.robot_script_repo import script_digest
from src.services.report_service import ReportService
from src.services.test_assets import profile_variables, resource_contents, snapshot_profile, write_resources
from src.services.workflow_data import WORKFLOW_OUTPUT_FILE, merge_workflow_inputs, read_workflow_outputs


def _resolve_venv_python() -> str:
    """Return the venv python.exe, falling back to sys.executable."""
    backend_root = Path(__file__).parent.parent.parent
    for candidate in [
        backend_root / ".venv" / "Scripts" / "python.exe",  # Windows
        backend_root / ".venv" / "bin" / "python",           # Unix/macOS
    ]:
        if candidate.exists():
            return str(candidate)
    return sys.executable


_PYTHON_EXE = _resolve_venv_python()


_LOCAL_ROBOT_ENV = frozenset({
    "PATH", "HOME", "LANG", "LC_ALL", "TZ", "DISPLAY", "WAYLAND_DISPLAY",
    "XAUTHORITY", "XDG_RUNTIME_DIR", "PLAYWRIGHT_BROWSERS_PATH",
    "PLAYWRIGHT_NODEJS_PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "SYSTEMDRIVE",
})


def _build_robot_env(*, remote: bool = False) -> dict[str, str]:
    from src.core.config import get_settings
    from src.core.security import create_captcha_token

    env = {} if remote else {
        key: value for key, value in os.environ.items() if key.upper() in _LOCAL_ROBOT_ENV
    }
    env["AUTOTEST_API_URL"] = get_settings().internal_api_url
    env["AUTOTEST_CAPTCHA_TOKEN"] = create_captcha_token()
    return env


def _robot_command(args: list[str], timeout_sec: float) -> list[str]:
    """ROBOT_RUN_AS_USER 有設定時，以另一個系統使用者執行 robot / pabot。

    腳本能執行任意程式；換成另一個使用者後，它讀不到後端行程的環境變數（/proc/<pid>/environ）
    與只給後端使用者的資料庫、資料目錄。umask 000 讓後端能讀取並清掉子程序產生的檔案。
    需要 sudoers：`<後端使用者> ALL=(<runner>) NOPASSWD:SETENV: ALL`（見 backend/Dockerfile）。
    """
    from src.core.config import get_settings

    user = get_settings().robot_run_as_user
    if not user:
        return args
    # 後端無權 kill 另一個使用者的行程：逾時改由 runner 端的 timeout 整組結束（含 Chromium）
    limit = str(int(timeout_sec))
    return ["sudo", "-n", "-E", "-H", "-u", user, "--", "sh", "-c", 'umask 000 && exec "$@"', "sh",
            "timeout", "--kill-after=10", limit, *args]


def _make_shared_dir(path: str) -> None:
    """robot 以另一個使用者執行時，它要能寫入後端建立的暫存目錄。"""
    from src.core.config import get_settings

    if get_settings().robot_run_as_user:
        os.chmod(path, 0o777)


MAX_RF_CODE_BYTES = 200 * 1024  # trial-run / 上傳單檔上限外再加一道防線
_CASE_VARIABLE_FILE = "case_variables.json"


def _normalize_rf_var_name(raw: Optional[str]) -> Optional[str]:
    """從 '${USERNAME}' / '$USERNAME' / 'USERNAME' 抽出合法 RF 變數名，不合法則回 None。"""
    if not raw:
        return None
    name = raw.strip()
    if name.startswith("${") and name.endswith("}"):
        name = name[2:-1].strip()
    elif name.startswith("$"):
        name = name[1:].strip()
    if not normalize(name, ignore="_") or any(ch in name for ch in ("\r", "\n", "\x00", "{", "}")):
        return None
    return name


def _resolve_case_variables(
    test_data_items, actual_values: Optional[dict] = None, db_values: Optional[dict[str, str]] = None,
    profile_values: Optional[dict[str, str]] = None,
) -> dict[str, str]:
    """依序套用案例預設值、環境變數、查詢資料列及清單覆寫值。"""
    variables: dict[str, tuple[str, str]] = {}
    name_to_var: dict[str, str] = {}

    ordered = sorted(test_data_items or [], key=lambda td: (td.row_index is None, td.row_index or 0))
    for td in ordered:
        var_name = _normalize_rf_var_name(getattr(td, "rf_variable", None)) or _normalize_rf_var_name(
            getattr(td, "field_name", None)
        )
        if not var_name:
            continue
        field_name = (getattr(td, "field_name", None) or "").strip()
        if field_name:
            name_to_var[field_name] = var_name
        val = getattr(td, "field_value", None)
        if val is not None:
            variables[normalize(var_name, ignore="_")] = (var_name, str(val))

    for var_name, value in {**(profile_values or {}), **(db_values or {})}.items():
        variables[normalize(var_name, ignore="_")] = (var_name, value)

    if isinstance(actual_values, dict):
        for raw_key, raw_val in actual_values.items():
            if raw_val is None or str(raw_val) == "":
                continue
            key_str = str(raw_key).strip()
            var_name = name_to_var.get(key_str) or _normalize_rf_var_name(key_str)
            if var_name:
                key = normalize(var_name, ignore="_")
                original_name = variables[key][0] if key in variables else var_name
                variables[key] = (original_name, str(raw_val))

    return dict(variables.values())


def _read_disk_robot_script(settings, case_number: Optional[str]) -> Optional[str]:
    if not case_number:
        return None
    script_path = os.path.join(settings.robot_scripts_dir, f"{case_number}.robot")
    if os.path.exists(script_path):
        with open(script_path, "r", encoding="utf-8") as f:
            return f.read()
    return None


def _copy_report_tree(source: str, destination: str) -> None:
    def ignore_links(directory: str, names: list[str]) -> list[str]:
        return [name for name in names if name == WORKFLOW_OUTPUT_FILE or os.path.islink(os.path.join(directory, name))]

    shutil.copytree(source, destination, dirs_exist_ok=True, ignore=ignore_links)


async def _run_robot_job(
    workdir: str,
    tool: str,
    tests: list[str],
    outputdir: str,
    timeout_sec: float,
    processes: int = 1,
    target=None,
    case_variables: bool = False,
) -> dict:
    """在 workdir 執行 robot / pabot，輸出寫在 workdir/outputdir/output.xml。

    tests、outputdir 都是相對 workdir 的路徑。target 是 admin 登記的執行環境（spec 005）時送到
    該 runner；內建環境（target 為 None 或沒有 url）在 EXECUTION_RUNNER=remote 時交給 runner 容器
    （腳本在那裡執行，碰不到後端的金鑰與資料庫），否則在本機以子程序執行。
    回傳 {"timed_out": bool, "stderr": str}；runner 連不上時 raise RunnerError。
    """
    from src.core.config import get_settings

    remote_url = getattr(target, "url", None)
    if remote_url or get_settings().execution_runner == "remote":
        from src.execution.runner_client import run_remote

        spec = {"tool": tool, "tests": tests, "outputdir": outputdir,
                "timeout": int(timeout_sec), "processes": processes}
        if case_variables:
            spec["case_variables"] = True
        result = await run_remote(workdir, spec, _build_robot_env(remote=True), url=remote_url,
                                  token=target.token if remote_url else None)
        return {"timed_out": bool(result.get("timed_out")), "stderr": result.get("stderr_tail", "")}

    import subprocess
    from src.execution.runner_client import unmanaged_process

    env = _build_robot_env()
    if tool == "robot":
        args = [_PYTHON_EXE, "-m", "robot"]
    else:
        # pabot 5.x 沒有 __main__，python -m pabot 會直接失敗
        args = [_PYTHON_EXE, "-m", "pabot.pabot", "--processes", str(processes)]
    if case_variables:
        args += ["--variablefile", _CASE_VARIABLE_FILE]
    args += ["--outputdir", outputdir, "--output", "output.xml", "--nostatusrc", *tests]
    cmd = _robot_command(args, timeout_sec=max(1, timeout_sec - 5))

    def _run_sync() -> dict:
        try:
            # cwd 設在工作目錄：pabot 會在目前目錄寫 .pabotsuitenames
            completed = subprocess.run(cmd, capture_output=True, timeout=timeout_sec, env=env, cwd=workdir)
        except subprocess.TimeoutExpired:
            return {"timed_out": True, "stderr": ""}
        stderr = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        # ROBOT_RUN_AS_USER 時逾時由 runner 端的 timeout 結束，exit code 124 / 137
        return {"timed_out": completed.returncode in (124, 137) and bool(get_settings().robot_run_as_user),
                "stderr": stderr}

    loop = asyncio.get_event_loop()
    with unmanaged_process():
        return await loop.run_in_executor(None, _run_sync)

def _with_overrides(params: dict, linux_environment_id: Optional[str],
                    windows_environment_id: Optional[str]) -> dict:
    """執行時改選的環境依類型存成 {"linux": id, "windows": id}；沒有改選時不加這個鍵。"""
    overrides = {"linux": linux_environment_id, "windows": windows_environment_id}
    overrides = {kind: env_id for kind, env_id in overrides.items() if env_id}
    return {**params, "environment_overrides": overrides} if overrides else params


def _environment_fields(target) -> dict:
    """CaseResult 保存執行當下的環境（spec 005）。"""
    if target is None:
        return {}
    return {"runner_environment_id": target.id, "runner_environment_name": target.name}


from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import AsyncSessionLocal
from src.execution.events import EventSink
from src.execution.worker import PRIORITY_CHECKLIST, PRIORITY_TRIAL_RUN
from src.execution.runner_client import BUSY_WAIT_SEC as _RUNNER_BUSY_WAIT_SEC
from src.models.execution_record import ExecutionRecord
from src.repositories.checklist_repo import ChecklistRepository
from src.repositories.execution_repo import ExecutionRepository


class ExecutionService:
    def __init__(self, session: Optional[AsyncSession]) -> None:
        self._session = session
        if session is not None:
            self._cl_repo = ChecklistRepository(session)
            self._exec_repo = ExecutionRepository(session)

    async def run_checklist_parallel(
        self,
        checklist_id: str,
        parallel_mode: bool,
        max_workers: int,
        schedule_id: Optional[str] = None,
        linux_environment_id: Optional[str] = None,
        windows_environment_id: Optional[str] = None,
        *,
        ci_token_id: str | None = None,
        ci_request_key: str | None = None,
        environment_profile_id: str | None = None,
    ) -> ExecutionRecord:
        """linux_environment_id / windows_environment_id：這次把整批同類型案例改送到指定環境
        （spec 005），呼叫端應先以 RunnerEnvironmentService.require_kind 驗證。"""
        from src.core.config import get_settings
        # 以 PARALLEL_MAX_WORKERS 為上限，避免請求直接決定 pabot --processes 數量
        max_workers = max(1, min(max_workers, get_settings().parallel_max_workers))
        checklist = await self._cl_repo.get_with_items(checklist_id)
        profile = await snapshot_profile(self._session, environment_profile_id)
        workflow_outputs = getattr(checklist, "workflow_outputs", None)
        if isinstance(workflow_outputs, dict):
            parallel_mode, max_workers = False, 1
        if ci_token_id and (not checklist or not checklist.items):
            raise ValueError("CI 執行需要至少一個測試案例")
        ci_fields = {"ci_token_id": ci_token_id, "ci_request_key": ci_request_key} if ci_token_id else {}
        record = await self._exec_repo.create_for_checklist(
            checklist_id=checklist_id,
            parallel_mode=parallel_mode,
            max_workers=max_workers,
            schedule_id=schedule_id,
            **ci_fields,
        )
        await self._session.flush()

        if not checklist or not checklist.items:
            await self._exec_repo.update_status(record.id, status="completed", passed_count=0, failed_count=0, total_count=0)
            return record

        case_ids = [item.test_case_id for item in checklist.items]
        concurrency = max_workers if parallel_mode else 1
        params = {"case_ids": case_ids, "concurrency": concurrency}
        if profile:
            params["environment_profile"] = profile
        if isinstance(workflow_outputs, dict):
            params["workflow_outputs"] = {cid: workflow_outputs[cid] for cid in case_ids if cid in workflow_outputs}
            if checklist.workflow_reconciliation:
                params["workflow_reconciliation"] = checklist.workflow_reconciliation
        # 只排入佇列，由 ExecutionWorker 領取執行；參數於觸發當下存成快照
        await self._enqueue(
            record.id,
            params=_with_overrides(params, linux_environment_id, windows_environment_id),
            priority=PRIORITY_CHECKLIST,
            total_count=len(case_ids),
        )
        return record

    async def run_trial(self, source_case_id: str, rf_code: Optional[str] = None, case_name: Optional[str] = None,
                        environment_id: Optional[str] = None) -> ExecutionRecord:
        """Phase 27: Execute trial run with optional RF code override.

        environment_id：這次改用的執行環境，未指定時用案例的預設環境（spec 005）。
        """
        record = await self._exec_repo.create_for_trial_run(source_case_id=source_case_id)
        profile = await snapshot_profile(self._session)
        # 試跑是使用者在案例頁等待結果的互動操作，優先於清單執行
        await self._enqueue(
            record.id,
            params={"rf_code": rf_code, "case_name": case_name,
                    **({"environment_id": environment_id} if environment_id else {}),
                    **({"environment_profile": profile} if profile else {})},
            priority=PRIORITY_TRIAL_RUN,
            total_count=1,
        )
        return record

    async def _enqueue(self, execution_id: str, params: dict, priority: int, total_count: int) -> None:
        from datetime import datetime
        from src.execution.worker import emit_queue_positions, get_worker

        await self._exec_repo.update(
            execution_id,
            status="pending",
            params=params,
            priority=priority,
            queued_at=datetime.now(),
            total_count=total_count,
        )
        await self._session.flush()
        await emit_queue_positions(self._session)
        # 先 commit 再通知 worker，worker 才看得到這筆 pending
        await self._session.commit()
        get_worker().notify()

    @staticmethod
    async def _execute_trial_bg(execution_id: str, source_case_id: str, rf_code: Optional[str] = None, case_name: Optional[str] = None,
                                environment_id: Optional[str] = None, *,
                                case_environments: Optional[dict[str, Optional[str]]] = None,
                                release_environment: Optional[Callable[[str], None]] = None,
                                environment_profile: Optional[dict] = None) -> None:
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from src.core.config import get_settings
        from src.models.test_case import TestCase

        settings = get_settings()
        sink = EventSink(execution_id)

        target = None
        target_error: Optional[str] = None
        db_rf_code: Optional[str] = None
        case = None
        async with AsyncSessionLocal() as session:
            res = await session.execute(
                select(TestCase)
                .options(selectinload(TestCase.test_data))
                .where(TestCase.id == source_case_id, TestCase.is_deleted.is_(False))
            )
            case = res.scalar_one_or_none()
            if case_environments is not None and source_case_id not in case_environments:
                case = None
            if case:
                from src.services.runner_environment_service import EnvironmentUnavailable, RunnerEnvironmentService
                destination = (
                    case_environments[source_case_id] if case_environments is not None
                    else environment_id or case.runner_environment_id
                )
                try:
                    target = await RunnerEnvironmentService(session).resolve(destination)
                except EnvironmentUnavailable as exc:
                    target_error = str(exc)
            # DB-first read path (mirrors get_robot_script + trial-run guard)
            if case and not rf_code:
                from src.repositories.robot_script_repo import RobotScriptRepository
                _rec = await RobotScriptRepository(session).get_by_case_id(source_case_id)
                if _rec and _rec.rf_code and _rec.rf_code.strip():
                    db_rf_code = _rec.rf_code

        if not case:
            async with AsyncSessionLocal() as session:
                await ExecutionRepository(session).update_status(execution_id, status="error")
                await session.commit()
            await sink.emit({"event": "execution_error", "execution_id": execution_id, "message": "案例不存在", "__done__": True})
            return

        case_number = case.case_number
        case_version = case.version or 1
        # Phase 27: Use provided rf_code if available, otherwise DB, otherwise file
        robot_code: Optional[str] = rf_code or db_rf_code or _read_disk_robot_script(settings, case_number)

        await sink.emit({"event": "case_started", "execution_id": execution_id, "case_id": source_case_id, "case_number": case_number})

        _report_dest = os.path.join(settings.execution_reports_dir, execution_id)
        profile_values = profile_variables(environment_profile)
        if target_error:
            result = {"status": "error", "elapsed_ms": 0, "failure_message": target_error}
        elif robot_code and case.db_test_data:
            result = await ExecutionService._run_db_test_rows(
                source=case.db_test_data, test_data_items=case.test_data, actual_values=None,
                case_id=source_case_id, robot_code=robot_code, timeout_sec=60,
                report_dest=_report_dest, target=target, profile_values=profile_values,
            )
        else:
            result = await ExecutionService._run_single_case_with_timeout(
                case_id=source_case_id, robot_code=robot_code, timeout_sec=60, report_dest=_report_dest,
                target=target, variables=_resolve_case_variables(case.test_data, profile_values=profile_values),
            )

        if release_environment and case_environments and (env_id := case_environments.get(source_case_id)):
            release_environment(env_id)

        case_status = result.get("status", "error")
        passed = 1 if case_status == "passed" else 0
        failed = 0 if case_status == "passed" else 1

        await sink.emit({
            "event": "case_completed",
            "execution_id": execution_id,
            "case_id": source_case_id,
            "case_number": case_number,
            "status": case_status,
            "elapsed_ms": result.get("elapsed_ms", 0),
            "message": result.get("failure_message") or "",
        })

        final_status = "completed" if case_status == "passed" else "failed"

        async with AsyncSessionLocal() as session:
            from src.models.case_result import CaseResult
            from src.models.case_chat_message import CaseChatMessage, ChatMessageType
            from src.models.base import generate_uuid
            from datetime import datetime, timezone
            import json

            cr = CaseResult(
                id=generate_uuid(),
                execution_id=execution_id,
                test_case_id=source_case_id,
                case_version=case_version,
                status=case_status,
                elapsed_ms=result.get("elapsed_ms", 0),
                failure_message=result.get("failure_message"),
                position=0,
                data_iterations=result.get("data_iterations"),
                script_sha256=result.get("script_sha256"),
                **_environment_fields(target),
            )
            cr.media = [ExecutionMedia(**media) for media in result.get("media", [])]
            session.add(cr)

            # Phase 27: Create trial run result message
            trial_result_msg = CaseChatMessage(
                id=generate_uuid(),
                case_id=source_case_id,
                role="system",
                type=ChatMessageType.TRIAL_RUN_RESULT,
                content=json.dumps({
                    "execution_id": execution_id,
                    "status": case_status,
                    "elapsed_ms": result.get("elapsed_ms", 0),
                    "error_message": result.get("failure_message") or "",
                    "screenshot_paths": [
                        media["file_path"] for media in result.get("media", [])
                        if media["media_type"] == "screenshot"
                    ],
                })
            )
            session.add(trial_result_msg)

            await ExecutionRepository(session).update(
                execution_id,
                status=final_status,
                passed_count=passed,
                failed_count=failed,
                total_count=1,
                finished_at=datetime.now(),
            )
            await session.commit()
            # 先寫入最終狀態再送結束事件，前端收到後重新查詢才會拿到最終狀態
            await sink.emit({
                "event": "execution_completed",
                "execution_id": execution_id,
                "status": final_status,
                "passed": passed,
                "failed": failed,
                "total": 1,
                "report_url": f"/api/v1/executions/{execution_id}/results",
                "__done__": True,
            })

            # Phase 27: If trial failed, trigger AI analysis
            if case_status == "failed":
                await ExecutionService._trigger_ai_analysis(
                    session=session,
                    case_id=source_case_id,
                    case_name=case_name or f"Trial Run {execution_id}",
                    error_message=result.get("failure_message") or "Unknown error",
                    rf_code=robot_code or ""
                )

    @staticmethod
    async def _trigger_ai_analysis(session, case_id: str, case_name: str, error_message: str, rf_code: str) -> None:
        """Phase 27: Trigger AI analysis for failed trial run and append suggestion."""
        from src.models.case_chat_message import CaseChatMessage, ChatMessageType
        from src.models.base import generate_uuid
        from src.models.test_case import TestCase
        from src.core.config import get_settings
        from src.core.llm_provider import get_provider
        from src.services.case_ai_policy import CaseAIUnavailable, resolve_case_model

        try:
            case = await session.get(TestCase, case_id) if case_id else None
            if case is None or case.is_deleted:
                return
            settings = get_settings()
            model = await resolve_case_model(session, case.system_category, settings.default_llm_model)
            # Build analysis prompt
            prompt = ExecutionService._generate_trial_run_analysis_prompt(
                case_name=case_name,
                error_message=error_message,
                rf_code=rf_code
            )

            # Call AI to get suggestion
            provider = get_provider(model, settings)
            suggestion = await provider.complete(prompt)

            # Save AI suggestion as chat message
            analysis_msg = CaseChatMessage(
                id=generate_uuid(),
                case_id=case_id,
                role="assistant",
                type=ChatMessageType.CHAT,
                content=suggestion
            )
            session.add(analysis_msg)
            await session.commit()
        except CaseAIUnavailable:
            return
        except Exception as e:
            # Silently fail if AI analysis fails
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"AI analysis failed for case {case_id}: {str(e)}")

    @staticmethod
    def _generate_trial_run_analysis_prompt(case_name: str, error_message: str, rf_code: str) -> str:
        """Phase 27: Generate prompt for AI to analyze trial run failure."""
        return f"""案例 "{case_name}" 的試跑失敗。

失敗訊息：
{error_message}

當前 Robot Framework 程式碼：
```robot
{rf_code}
```

請分析失敗原因並提供修正建議。如可能，請提供更新後的 RF 程式碼片段。"""

    @staticmethod
    async def _execute_all_cases_bg(execution_id: str, case_ids: list[str], max_workers: int,
                                    environment_overrides: Optional[dict] = None, *,
                                    case_environments: Optional[dict[str, Optional[str]]] = None,
                                    release_environment: Optional[Callable[[str], None]] = None,
                                    workflow_outputs: Optional[dict[str, list[str]]] = None,
                                    workflow_reconciliation: Optional[dict] = None,
                                    environment_profile: Optional[dict] = None) -> None:
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload
        from src.core.config import get_settings
        from src.models.checklist_item import ChecklistItem
        from src.models.robot_script import RobotScript
        from src.models.test_case import TestCase
        from src.services.runner_environment_service import EnvironmentUnavailable, RunnerEnvironmentService

        settings = get_settings()
        sink = EventSink(execution_id)
        environment_overrides = environment_overrides or {}
        reconciliation = None
        profile_values = profile_variables(environment_profile)

        # 依實際使用的執行環境分組（spec 005）：案例的預設環境，或這次依類型改選的環境
        groups: dict[str, list[str]] = {}
        targets: dict[str, object] = {}
        unavailable: dict[str, str] = {}  # case_id → 無法執行的原因
        case_number_map: dict[str, str] = {}
        case_scripts: dict[str, Optional[str]] = {}
        case_versions: dict[str, int] = {}
        case_variables: dict[str, dict[str, str]] = {}
        case_data_inputs: dict[str, tuple[dict, list, Optional[dict], dict[str, str]]] = {}

        async with AsyncSessionLocal() as session:
            env_service = RunnerEnvironmentService(session)
            case_envs: dict[str, Optional[str]] = {}
            cases_by_id: dict[str, TestCase] = {}
            if case_ids:
                res = await session.execute(
                    select(TestCase)
                    .options(selectinload(TestCase.test_data))
                    .where(TestCase.id.in_(case_ids), TestCase.is_deleted.is_(False))
                )
                for c in res.scalars().all():
                    cases_by_id[c.id] = c

            # DB 內的 RF 腳本（source of truth），缺失才退回磁碟
            db_scripts: dict[str, str] = {}
            if cases_by_id:
                sr = await session.execute(
                    select(RobotScript).where(RobotScript.test_case_id.in_(list(cases_by_id)))
                )
                for rec in sr.scalars().all():
                    if rec.rf_code and rec.rf_code.strip():
                        db_scripts[rec.test_case_id] = rec.rf_code

            # 清單項的 actual_values 覆寫值（依 ExecutionRecord.checklist_id 查詢）
            actual_values_by_case: dict[str, dict] = {}
            exec_row = await session.get(ExecutionRecord, execution_id)
            if exec_row and exec_row.checklist_id:
                ci_res = await session.execute(
                    select(ChecklistItem).where(ChecklistItem.checklist_id == exec_row.checklist_id)
                )
                for ci in ci_res.scalars().all():
                    if ci.actual_values:
                        try:
                            parsed_av = json.loads(ci.actual_values)
                            if isinstance(parsed_av, dict):
                                actual_values_by_case[ci.test_case_id] = parsed_av
                        except (ValueError, TypeError):
                            pass

            for cid in case_ids:
                case = cases_by_id.get(cid)
                if case and (case_environments is None or cid in case_environments):
                    case_number_map[cid] = case.case_number
                    case_envs[cid] = case.runner_environment_id
                    case_versions[cid] = case.version or 1
                    case_scripts[cid] = db_scripts.get(cid) or _read_disk_robot_script(settings, case.case_number)
                    if case_scripts[cid]:
                        case_variables[cid] = _resolve_case_variables(
                            case.test_data, actual_values_by_case.get(cid), profile_values=profile_values,
                        )
                        if case.db_test_data:
                            case_data_inputs[cid] = (case.db_test_data, list(case.test_data),
                                                     actual_values_by_case.get(cid), profile_values)

            destinations = case_environments
            if destinations is None:
                destinations = await env_service.route_cases(case_envs, environment_overrides)
            failures: dict[Optional[str], str] = {}
            for cid in case_ids:
                if cid not in case_envs:
                    # 案例已刪除：沿用原本的行為，交給內建環境回報「尚無 RF 程式碼」
                    groups.setdefault("__missing__", []).append(cid)
                    continue
                env_id = destinations[cid]
                if env_id not in targets and env_id not in failures:
                    try:
                        targets[env_id] = await env_service.resolve(env_id)
                    except EnvironmentUnavailable as exc:
                        failures[env_id] = str(exc)
                if env_id in failures:
                    unavailable[cid] = failures[env_id]
                else:
                    groups.setdefault(env_id, []).append(cid)

        if release_environment and case_environments:
            for env_id in set(case_environments.values()) - groups.keys():
                if env_id:
                    release_environment(env_id)

        positions = {cid: idx for idx, cid in enumerate(case_ids)}

        async def run_group(env_id: str, group: list[str]) -> tuple[int, int, int]:
            target = targets.get(env_id)
            workers = max_workers if getattr(target, "kind", "linux") == "linux" else 1
            # Pabot 的命令列變數會套用到整批 suite。有測資時，每個案例需用自己的 Robot 程序。
            if (workers > 1 and len(group) > 1 and len(groups) == 1
                    and not any(case_variables.get(cid) or cid in case_data_inputs for cid in group)):
                return await ExecutionService._run_pabot(
                    execution_id, group, case_number_map, workers, settings, sink,
                    target=target, positions=positions, case_scripts=case_scripts, case_versions=case_versions,
                )
            return await ExecutionService._run_individual_cases(
                execution_id, group, case_number_map, settings, sink, target=target,
                positions=positions, case_scripts=case_scripts, case_versions=case_versions,
                case_variables=case_variables, max_workers=workers,
                case_data_inputs=case_data_inputs,
            )

        async def run_reserved_group(env_id: str, group: list[str]) -> tuple[int, int, int]:
            try:
                return await run_group(env_id, group)
            finally:
                if release_environment:
                    release_environment(env_id)

        try:
            if workflow_outputs is not None:
                try:
                    passed, failed, total, outputs = await ExecutionService._run_workflow_cases(
                        execution_id, case_ids, workflow_outputs, case_number_map, sink,
                        targets={cid: targets.get(env_id) for env_id, group in groups.items() for cid in group},
                        unavailable=unavailable, case_versions=case_versions, case_scripts=case_scripts,
                        case_variables=case_variables, case_data_inputs=case_data_inputs,
                        reports_dir=settings.execution_reports_dir,
                    )
                finally:
                    if release_environment:
                        for env_id in groups:
                            release_environment(env_id)
                if workflow_reconciliation:
                    from src.services.workflow_reconciliation import evaluate_reconciliation

                    reconciliation = (
                        {"status": "skipped", "message": "流程階段未通過，略過交易對帳", "checks": []}
                        if failed else await evaluate_reconciliation(workflow_reconciliation, outputs, AsyncSessionLocal)
                    )
            else:
                outcomes = await asyncio.gather(
                    *(run_reserved_group(e, g) for e, g in groups.items()), return_exceptions=True,
                )
                for outcome in outcomes:
                    if isinstance(outcome, BaseException):
                        raise outcome
                passed = sum(o[0] for o in outcomes)
                failed = sum(o[1] for o in outcomes)
                total = sum(o[2] for o in outcomes)
                if unavailable:
                    await ExecutionService._record_unavailable(
                        execution_id, unavailable, case_number_map, case_versions, positions, sink)
                    failed += len(unavailable)
                    total += len(unavailable)
        except Exception as exc:
            async with AsyncSessionLocal() as session:
                from datetime import datetime, timezone
                exec_repo = ExecutionRepository(session)
                await exec_repo.update(execution_id, status="error", finished_at=datetime.now())
                await session.commit()
            await sink.emit({"event": "execution_error", "execution_id": execution_id, "message": str(exc), "__done__": True})
            return

        reconciliation_passed = reconciliation is None or reconciliation["status"] == "passed"
        final_status = "completed" if failed == 0 and reconciliation_passed else "failed"

        async with AsyncSessionLocal() as session:
            from datetime import datetime, timezone
            exec_repo = ExecutionRepository(session)
            await exec_repo.update(
                execution_id,
                status=final_status,
                passed_count=passed,
                failed_count=failed,
                total_count=total,
                finished_at=datetime.now(),
                **({"reconciliation": reconciliation} if reconciliation else {}),
            )
            await session.commit()

        # 先寫入最終狀態再送結束事件，前端收到後重新查詢才會拿到最終狀態
        await sink.emit({
            "event": "execution_completed",
            "execution_id": execution_id,
            "status": final_status,
            "passed": passed,
            "failed": failed,
            "total": total,
            "report_url": f"/api/v1/executions/{execution_id}/results",
            "__done__": True,
        })

    @staticmethod
    async def _record_unavailable(
        execution_id: str,
        reasons: dict[str, str],
        case_number_map: dict[str, str],
        case_versions: dict[str, int],
        positions: dict[str, int],
        sink: EventSink,
    ) -> None:
        """執行環境無法使用的案例直接記為 error，不送出執行。"""
        from src.models.base import generate_uuid
        from src.models.case_result import CaseResult

        async with AsyncSessionLocal() as session:
            for cid, reason in reasons.items():
                session.add(CaseResult(
                    id=generate_uuid(), execution_id=execution_id, test_case_id=cid,
                    case_version=case_versions.get(cid, 1),
                    status="error", elapsed_ms=0, failure_message=reason, position=positions.get(cid, 0),
                ))
            await session.commit()
        for cid, reason in reasons.items():
            await sink.emit({
                "event": "case_completed", "execution_id": execution_id, "case_id": cid,
                "case_number": case_number_map.get(cid, ""), "status": "error", "elapsed_ms": 0,
                "message": reason,
            })

    @staticmethod
    async def _run_individual_cases(
        execution_id: str,
        case_ids: list[str],
        case_number_map: dict[str, str],
        settings,
        sink: EventSink,
        target=None,
        positions: Optional[dict[str, int]] = None,
        *,
        case_scripts: dict[str, Optional[str]],
        case_versions: dict[str, int],
        case_variables: dict[str, dict[str, str]],
        max_workers: int,
        case_data_inputs: Optional[dict[str, tuple[dict, list, Optional[dict], dict[str, str]]]] = None,
    ) -> tuple[int, int, int]:
        passed = 0
        failed = 0

        for offset in range(0, len(case_ids), max_workers):
            batch = case_ids[offset:offset + max_workers]
            batch_positions = [(positions or {}).get(cid, idx) for idx, cid in enumerate(batch, offset)]
            for cid in batch:
                await sink.emit({
                    "event": "case_started",
                    "execution_id": execution_id,
                    "case_id": cid,
                    "case_number": case_number_map.get(cid, ""),
                })
            results = await asyncio.gather(
                *(ExecutionService._run_checklist_case(
                    cid, case_scripts.get(cid), target,
                    report_dest=os.path.join(settings.execution_reports_dir, execution_id, case_number_map.get(cid) or f"case_{pos}"),
                    variables=case_variables.get(cid), data_input=(case_data_inputs or {}).get(cid),
                ) for cid, pos in zip(batch, batch_positions)), return_exceptions=True,
            )
            for cid, pos, result in zip(batch, batch_positions, results):
                if isinstance(result, BaseException):
                    raise result
                await ExecutionService._record_checklist_case_result(
                    execution_id, cid, case_number_map.get(cid, ""), case_versions.get(cid, 1), pos, result, target, sink,
                )
                if result.get("status") == "passed":
                    passed += 1
                else:
                    failed += 1

        return passed, failed, len(case_ids)

    @staticmethod
    async def _run_workflow_cases(
        execution_id: str, case_ids: list[str], workflow_outputs: dict[str, list[str]],
        case_number_map: dict[str, str], sink: EventSink, *, targets: dict, unavailable: dict[str, str],
        case_versions: dict[str, int], case_scripts: dict[str, Optional[str]], case_variables: dict[str, dict[str, str]],
        case_data_inputs: dict[str, tuple[dict, list, Optional[dict], dict[str, str]]], reports_dir: str,
    ) -> tuple[int, int, int, dict[str, str]]:
        passed = 0
        workflow_inputs: dict[str, str] = {}
        stopped_at: str | None = None
        for position, case_id in enumerate(case_ids):
            case_number = case_number_map.get(case_id) or f"case_{position}"
            target = targets.get(case_id)
            if stopped_at is not None:
                result = {"status": "skipped", "failure_message": f"前一階段 {stopped_at} 未通過，流程已停止"}
            elif case_id in unavailable:
                result = {"status": "error", "failure_message": unavailable[case_id]}
            else:
                await sink.emit({"event": "case_started", "execution_id": execution_id,
                                 "case_id": case_id, "case_number": case_number})
                result = await ExecutionService._run_checklist_case(
                    case_id, case_scripts.get(case_id), target,
                    report_dest=os.path.join(reports_dir, execution_id, case_number),
                    variables=case_variables.get(case_id), data_input=case_data_inputs.get(case_id),
                    workflow_inputs=workflow_inputs, output_names=workflow_outputs.get(case_id),
                )
            if result.get("status") == "passed":
                passed += 1
                workflow_inputs.update(result.pop("workflow_outputs", {}))
            elif stopped_at is None:
                stopped_at = case_number
            await ExecutionService._record_checklist_case_result(
                execution_id, case_id, case_number, case_versions.get(case_id, 1), position, result, target, sink,
            )
        return passed, len(case_ids) - passed, len(case_ids), workflow_inputs

    @staticmethod
    async def _run_checklist_case(
        case_id: str, robot_code: Optional[str], target, *, report_dest: str,
        variables: Optional[dict[str, str]], data_input: Optional[tuple[dict, list, Optional[dict], dict[str, str]]],
        workflow_inputs: Optional[dict[str, str]] = None, output_names: Optional[list[str]] = None,
    ) -> dict:
        if data_input:
            source, test_data_items, actual_values, profile_values = data_input
            return await ExecutionService._run_db_test_rows(
                source=source, test_data_items=test_data_items, actual_values=actual_values,
                case_id=case_id, robot_code=robot_code, timeout_sec=300, report_dest=report_dest,
                target=target, workflow_inputs=workflow_inputs, output_names=output_names, profile_values=profile_values,
            )
        if workflow_inputs:
            variables = merge_workflow_inputs(variables, workflow_inputs)
        return await ExecutionService._run_single_case_with_timeout(
            case_id=case_id, robot_code=robot_code, timeout_sec=300,
            report_dest=report_dest, target=target, variables=variables,
            **({"output_names": output_names} if output_names else {}),
        )

    @staticmethod
    async def _record_checklist_case_result(
        execution_id: str, case_id: str, case_number: str, case_version: int, position: int,
        result: dict, target, sink: EventSink,
    ) -> None:
        from src.models.case_result import CaseResult

        status = result.get("status", "error")
        elapsed_ms = result.get("elapsed_ms", 0)
        failure_message = result.get("failure_message")
        async with AsyncSessionLocal() as session:
            row = CaseResult(
                execution_id=execution_id, test_case_id=case_id, case_version=case_version,
                status=status, elapsed_ms=elapsed_ms, failure_message=failure_message, position=position,
                data_iterations=result.get("data_iterations"), **_environment_fields(target),
                script_sha256=result.get("script_sha256"),
            )
            row.media = [ExecutionMedia(**media) for media in result.get("media", [])]
            session.add(row)
            await session.commit()
        await sink.emit({"event": "case_completed", "execution_id": execution_id, "case_id": case_id,
                         "case_number": case_number, "status": status, "elapsed_ms": elapsed_ms,
                         "message": failure_message or ""})

    @staticmethod
    async def _run_db_test_rows(
        *, source: dict, test_data_items: list, actual_values: Optional[dict], case_id: str,
        robot_code: Optional[str], timeout_sec: float, report_dest: str, target,
        workflow_inputs: Optional[dict[str, str]] = None, output_names: Optional[list[str]] = None,
        profile_values: Optional[dict[str, str]] = None,
    ) -> dict:
        from src.core.config import get_settings
        from src.services.db_test_data_service import DBTestDataSource, fetch_variables, resolve_connection

        try:
            data_source = DBTestDataSource.model_validate(source)
        except ValueError:
            return {"status": "error", "elapsed_ms": 0, "failure_message": "動態測資來源設定無效"}
        try:
            async with AsyncSessionLocal() as session:
                connection_string = await resolve_connection(session, data_source)
            rows = await fetch_variables(data_source, connection_string)
        except ValueError as exc:
            return {"status": "error", "elapsed_ms": 0, "failure_message": str(exc)}
        if output_names and len(rows) != 1:
            return {"status": "error", "elapsed_ms": 0,
                    "failure_message": "會輸出流程變數的階段，查詢須回傳一筆測資"}

        reports_root = Path(get_settings().execution_reports_dir).resolve()
        iterations = []
        media = []
        workflow_outputs = {}
        for number, values in enumerate(rows, 1):
            row_dest = Path(report_dest) / f"row-{number}"
            variables = _resolve_case_variables(test_data_items, actual_values, values, profile_values)
            if workflow_inputs:
                variables = merge_workflow_inputs(variables, workflow_inputs)
            result = await ExecutionService._run_single_case_with_timeout(
                case_id=case_id, robot_code=robot_code, timeout_sec=timeout_sec,
                report_dest=str(row_dest), target=target, variables=variables,
                **({"output_names": output_names} if output_names else {}),
            )
            report = row_dest / "report.html"
            report_path = None
            if report.is_file():
                report_path = Path(*report.resolve().relative_to(reports_root).parts[1:]).as_posix()
            iterations.append({
                "row_number": number, "status": result.get("status", "error"),
                "elapsed_ms": result.get("elapsed_ms", 0), "report_path": report_path,
            })
            media.extend(result.get("media", []))
            workflow_outputs.update(result.get("workflow_outputs", {}))

        failed = sum(row["status"] != "passed" for row in iterations)
        return {
            "status": "failed" if failed else "passed",
            "elapsed_ms": sum(row["elapsed_ms"] for row in iterations),
            "failure_message": f"{failed} / {len(rows)} 筆動態測資未通過" if failed else None,
            "data_iterations": iterations,
            "media": media,
            "workflow_outputs": workflow_outputs,
            "script_sha256": script_digest(robot_code),
        }

    @staticmethod
    async def _save_pabot_results(
        execution_id: str,
        case_ids: list[str],
        outcomes: dict[str, dict],
        case_number_map: dict[str, str],
        positions: Optional[dict[str, int]],
        case_versions: Optional[dict[str, int]],
        target,
        sink: EventSink,
        media_by_case: Optional[dict[str, list[dict]]] = None,
    ) -> tuple[int, int, int]:
        from src.models.base import generate_uuid
        from src.models.case_result import CaseResult

        if not case_ids:
            return 0, 0, 0
        media_by_case = media_by_case or {}
        async with AsyncSessionLocal() as session:
            for idx, cid in enumerate(case_ids):
                session.add(CaseResult(
                    id=generate_uuid(),
                    execution_id=execution_id,
                    test_case_id=cid,
                    case_version=(case_versions or {}).get(cid, 1),
                    position=positions.get(cid, idx) if positions else idx,
                    media=[ExecutionMedia(**media) for media in media_by_case.get(case_number_map.get(cid, ""), [])],
                    **outcomes[cid],
                    **_environment_fields(target),
                ))
            await session.commit()
        for cid in case_ids:
            outcome = outcomes[cid]
            await sink.emit({
                "event": "case_completed",
                "execution_id": execution_id,
                "case_id": cid,
                "case_number": case_number_map.get(cid, ""),
                "status": outcome["status"],
                "elapsed_ms": outcome["elapsed_ms"],
                "message": outcome["failure_message"] or "",
            })
        passed = sum(outcomes[cid]["status"] == "passed" for cid in case_ids)
        return passed, len(case_ids) - passed, len(case_ids)

    @staticmethod
    async def _run_pabot(
        execution_id: str,
        case_ids: list[str],
        case_number_map: dict[str, str],
        max_workers: int,
        settings,
        sink: EventSink,
        target=None,
        positions: Optional[dict[str, int]] = None,
        case_scripts: Optional[dict[str, Optional[str]]] = None,
        case_versions: Optional[dict[str, int]] = None,
    ) -> tuple[int, int, int]:
        resolved_scripts: list[tuple[str, str, str]] = []  # (case_id, case_number, rf_code)
        outcomes: dict[str, dict] = {}

        for cid in case_ids:
            case_number = case_number_map.get(cid)
            if case_scripts is not None and cid in case_scripts:
                code = case_scripts[cid]
            else:
                code = _read_disk_robot_script(settings, case_number)
            if case_number and code:
                resolved_scripts.append((cid, case_number, code))
            else:
                outcomes[cid] = {
                    "status": "skipped", "elapsed_ms": 0,
                    "failure_message": "尚無 RF 程式碼（請先透過 AI 對話生成或上傳）",
                }

        if not resolved_scripts:
            return await ExecutionService._save_pabot_results(
                execution_id, case_ids, outcomes, case_number_map, positions, case_versions, target, sink,
            )

        await sink.emit({
            "event": "pabot_started",
            "execution_id": execution_id,
            "total": len(resolved_scripts),
            "processes": max_workers,
        })

        import shutil as _shutil
        report_dest = os.path.join(settings.execution_reports_dir, execution_id)
        tmp_dir = None
        try:
            tmp_dir = tempfile.mkdtemp()
            output_dir = os.path.join(tmp_dir, "results")
            os.makedirs(output_dir, exist_ok=True)
            # 腳本與 libs 複製成獨立的工作目錄（runner 容器沒有 robot_scripts/），
            # 維持 robot_scripts/../libs 的相對位置，${CURDIR}/../libs 照常可用
            scripts_dir = os.path.join(tmp_dir, "robot_scripts")
            os.makedirs(scripts_dir, exist_ok=True)
            tests: list[str] = []
            for _cid, case_number, rf_code in resolved_scripts:
                dest_file = os.path.join(scripts_dir, f"{case_number}.robot")
                with open(dest_file, "w", encoding="utf-8") as f:
                    f.write(rf_code)
                tests.append(f"robot_scripts/{case_number}.robot")
            libs_dir = os.path.join(os.path.dirname(os.path.abspath(settings.robot_scripts_dir)), "libs")
            if os.path.isdir(libs_dir):
                await asyncio.to_thread(_shutil.copytree, libs_dir, os.path.join(tmp_dir, "libs"), dirs_exist_ok=True)
            for d in (tmp_dir, output_dir, scripts_dir):
                _make_shared_dir(d)
            await ExecutionService._stage_shared_resources(tmp_dir, [code for _, _, code in resolved_scripts])
            output_xml = os.path.join(output_dir, "output.xml")

            try:
                job = await _run_robot_job(tmp_dir, "pabot", tests, "results", timeout_sec=600,
                                           processes=max_workers, target=target)
                timed_out = job["timed_out"]
                stderr_text = job["stderr"]
            except Exception as exc:  # Runner 連不上時也要留下每個案例的結果
                timed_out = False
                stderr_text = str(exc)

            await asyncio.to_thread(_copy_report_tree, output_dir, report_dest)

            report = ReportService()
            per_test = []
            if os.path.isfile(output_xml) and not os.path.islink(output_xml):
                with open(output_xml, "r", encoding="utf-8", errors="replace") as f:
                    per_test = report.parse_per_test_results(f.read(report.MAX_XML_BYTES + 1))

            # 一個 .robot 檔可包含多筆測試，全部通過才算案例通過。
            per_case: dict[str, dict] = {}
            for test_result in per_test:
                agg = per_case.setdefault(
                    test_result["case_number"],
                    {"status": "passed", "elapsed_ms": 0, "failure_message": None},
                )
                agg["elapsed_ms"] += test_result.get("elapsed_ms", 0)
                if test_result["status"] != "passed":
                    agg["status"] = "failed"
                    if agg["failure_message"] is None:
                        agg["failure_message"] = test_result.get("failure_message")

            fallback_reason = "Pabot 執行逾時" if timed_out else "Pabot 未產生此案例的執行結果"
            if stderr_text:
                fallback_reason = f"{fallback_reason}：{stderr_text[:200]}"
            for cid, case_number, code in resolved_scripts:
                outcomes[cid] = per_case.get(case_number, {
                    "status": "timeout" if timed_out else "error",
                    "elapsed_ms": 0,
                    "failure_message": fallback_reason,
                })
                outcomes[cid]["script_sha256"] = script_digest(code)

            media_by_case = await asyncio.to_thread(report.collect_pabot_media, Path(report_dest)) if per_case else {}
            result = await ExecutionService._save_pabot_results(
                execution_id, case_ids, outcomes, case_number_map, positions, case_versions, target, sink,
                media_by_case=media_by_case,
            )
            if not per_case:
                await sink.emit({
                    "event": "pabot_error",
                    "execution_id": execution_id,
                    "message": fallback_reason,
                })
            return result

        finally:
            if tmp_dir and os.path.exists(tmp_dir):
                await asyncio.to_thread(_shutil.rmtree, tmp_dir, ignore_errors=True)

    @staticmethod
    async def _stage_shared_resources(workdir: str, scripts: list[str]) -> None:
        if not any("resources" in script.lower() for script in scripts):
            return
        async with AsyncSessionLocal() as session:
            resources = await resource_contents(session)
        if resources:
            await asyncio.to_thread(write_resources, workdir, resources)

    @staticmethod
    async def _run_single_case_with_timeout(
        case_id: str,
        robot_code: Optional[str],
        timeout_sec: float,
        report_dest: Optional[str] = None,
        target=None,
        variables: Optional[dict[str, str]] = None,
        output_names: Optional[list[str]] = None,
    ) -> dict:
        if robot_code is None:
            return {"status": "skipped", "elapsed_ms": 0, "failure_message": "尚無 RF 程式碼（請先透過 AI 對話生成或上傳）"}
        if len(robot_code.encode("utf-8")) > MAX_RF_CODE_BYTES:
            return {"status": "error", "elapsed_ms": 0, "failure_message": "RF code too large"}

        with tempfile.TemporaryDirectory() as tmp_dir:
            # Mirror the real robot_scripts/../libs layout so that scripts using
            # ${CURDIR}/../libs/... library imports still resolve when copied here.
            scripts_dir = os.path.join(tmp_dir, "robot_scripts")
            os.makedirs(scripts_dir, exist_ok=True)
            _make_shared_dir(tmp_dir)
            robot_file = os.path.join(scripts_dir, "test.robot")
            output_xml = os.path.join(tmp_dir, "output.xml")
            with open(robot_file, "w", encoding="utf-8") as f:
                f.write(robot_code)

            from src.core.config import get_settings
            real_libs_dir = os.path.join(os.path.dirname(get_settings().robot_scripts_dir), "libs")
            if os.path.isdir(real_libs_dir):
                import shutil as _shutil
                await asyncio.to_thread(_shutil.copytree, real_libs_dir, os.path.join(tmp_dir, "libs"), dirs_exist_ok=True)
            if output_names:
                workflow_library = Path(__file__).resolve().parents[2] / "libs" / "WorkflowOutputLibrary.py"
                destination = Path(tmp_dir) / "libs" / workflow_library.name
                if not destination.is_file():
                    destination.parent.mkdir(exist_ok=True)
                    await asyncio.to_thread(shutil.copyfile, workflow_library, destination)
            await ExecutionService._stage_shared_resources(tmp_dir, [robot_code])

            try:
                variable_file = Path(tmp_dir) / _CASE_VARIABLE_FILE
                if variables:
                    variable_file.write_text(json.dumps(variables, ensure_ascii=False), encoding="utf-8")
                result = await asyncio.wait_for(
                    ExecutionService._execute_robot_subprocess(
                        robot_file, output_xml, timeout_sec, target=target, case_variables=bool(variables),
                    ),
                    # 內層自己會在逾時後回報；這裡只是最後防線（含 runner 傳輸與等待忙碌的 Windows runner）
                    timeout=timeout_sec + 140 + _RUNNER_BUSY_WAIT_SEC,
                )
            except asyncio.TimeoutError:
                return {"status": "timeout", "elapsed_ms": int(timeout_sec * 1000),
                        "failure_message": "Execution timed out", "script_sha256": script_digest(robot_code)}
            finally:
                if variables:
                    variable_file.unlink(missing_ok=True)

            if output_names and result.get("status") == "passed":
                try:
                    result["workflow_outputs"] = read_workflow_outputs(Path(tmp_dir) / WORKFLOW_OUTPUT_FILE, output_names)
                except ValueError as exc:
                    result.update(status="error", failure_message=str(exc))

            if report_dest:
                await asyncio.to_thread(_copy_report_tree, tmp_dir, report_dest)
                result["media"] = await asyncio.to_thread(
                    ReportService().collect_media, Path(report_dest), Path(get_settings().execution_reports_dir),
                )

            result["script_sha256"] = script_digest(robot_code)
            return result

    @staticmethod
    async def _execute_robot_subprocess(
        robot_file: str,
        output_xml: str,
        timeout_sec: float,
        target=None,
        case_variables: bool = False,
    ) -> dict:
        import time
        start_ms = int(time.time() * 1000)

        workdir = os.path.dirname(os.path.abspath(output_xml))
        test = Path(os.path.relpath(os.path.abspath(robot_file), workdir)).as_posix()
        try:
            job = await asyncio.wait_for(
                _run_robot_job(workdir, "robot", [test], ".", timeout_sec, target=target,
                               case_variables=case_variables),
                timeout=timeout_sec + 130 + _RUNNER_BUSY_WAIT_SEC,
            )
        except asyncio.TimeoutError:
            elapsed = int(time.time() * 1000) - start_ms
            return {"status": "timeout", "elapsed_ms": elapsed, "failure_message": "Execution timed out"}
        except Exception as exc:
            elapsed = int(time.time() * 1000) - start_ms
            return {"status": "error", "elapsed_ms": elapsed, "failure_message": str(exc)}
        if job["timed_out"]:
            elapsed = int(time.time() * 1000) - start_ms
            return {"status": "timeout", "elapsed_ms": elapsed, "failure_message": "Execution timed out"}
        stderr_text = job["stderr"]

        elapsed = int(time.time() * 1000) - start_ms

        if not os.path.exists(output_xml):
            msg = f"output.xml not generated. stderr: {stderr_text[:500]}" if stderr_text else "output.xml not generated"
            return {"status": "error", "elapsed_ms": elapsed, "failure_message": msg}

        from src.services.report_service import ReportService
        with open(output_xml, "r", encoding="utf-8") as f:
            xml_content = f.read()

        report = ReportService()
        parsed = report.parse_xml(xml_content)
        failure_message = parsed.get("failure_message")
        if not failure_message and parsed["status"] == "error" and stderr_text:
            failure_message = f"RF initialization error: {stderr_text[:500]}"
        return {
            "status": parsed["status"],
            "elapsed_ms": parsed.get("elapsed_ms", elapsed),
            "failure_message": failure_message,
        }
