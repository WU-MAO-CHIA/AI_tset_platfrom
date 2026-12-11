"""執行佇列 worker（spec 003 第三階段）。

觸發端只寫入 status=pending 的 execution_records；本 worker 在後端啟動時開啟，
依「priority 高者優先、再依 queued_at」領取有空位的執行。各 Runner 分別限制
同時執行數，保留單一 uvicorn 行程，執行本體沿用 ExecutionService。
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

import src.core.database as core_db
from src.execution.events import EventSink
from src.execution.runner_client import ExecutionControl, execution_control
from src.models.execution_event import ExecutionEvent
from src.models.execution_record import ExecutionRecord
from src.models.runner_environment import KIND_WINDOWS
from src.models.test_case import TestCase
from src.services.runner_environment_service import RunnerEnvironmentService

logger = logging.getLogger(__name__)

PRIORITY_TRIAL_RUN = 10
PRIORITY_CHECKLIST = 0

_IDLE_POLL_SEC = 5.0
_HEARTBEAT_SEC = 15.0
_CLAIM_BATCH_SIZE = 64
_UNROUTED = "__unrouted__"


def _required_environments(routes: Mapping[str, Optional[str]]) -> set[str]:
    return {env_id for env_id in routes.values() if env_id} or {_UNROUTED}


async def claim_next_pending(
    active: Optional[Mapping[str, int]] = None, max_concurrent: int = 1,
) -> Optional[ExecutionRecord]:
    """略過目前無法取得全部環境額度的執行，並在領取時保存此次路由。"""
    active = active or {}
    async with core_db.AsyncSessionLocal() as session:
        env_service = RunnerEnvironmentService(session)
        pending = (
            select(ExecutionRecord)
            .where(ExecutionRecord.status == "pending")
            .order_by(
                ExecutionRecord.priority.desc(), ExecutionRecord.queued_at,
                ExecutionRecord.created_at, ExecutionRecord.id,
            )
            .limit(_CLAIM_BATCH_SIZE)
        )
        offset = 0
        while True:
            candidates = (await session.scalars(pending.offset(offset))).all()
            for record in candidates:
                params = record.params or {}
                case_ids = [record.source_case_id] if record.execution_type == "trial_run" else params.get("case_ids", [])
                defaults = {}
                if case_ids:
                    defaults = dict((await session.execute(
                        select(TestCase.id, TestCase.runner_environment_id)
                        .where(TestCase.id.in_(case_ids), TestCase.is_deleted.is_(False))
                    )).all())
                if record.execution_type == "trial_run":
                    if defaults and params.get("environment_id"):
                        defaults[record.source_case_id] = params["environment_id"]
                    routes = defaults
                else:
                    routes = await env_service.route_cases(defaults, params.get("environment_overrides") or {})

                required = _required_environments(routes)
                busy = required.intersection(active)
                kinds = await env_service.kinds(busy) if busy else {}
                if any(active[env_id] >= (1 if kinds.get(env_id) == KIND_WINDOWS else max_concurrent) for env_id in busy):
                    continue

                now = datetime.now()
                claimed = await session.execute(
                    update(ExecutionRecord)
                    .where(ExecutionRecord.id == record.id, ExecutionRecord.status == "pending")
                    .values(
                        status="running", started_at=now, heartbeat_at=now,
                        params={**params, "case_environments": routes},
                    )
                )
                await session.commit()
                if claimed.rowcount != 1:
                    return None
                await session.refresh(record)
                return record
            if len(candidates) < _CLAIM_BATCH_SIZE:
                return None
            offset += len(candidates)


async def emit_queue_positions(session: Optional[AsyncSession] = None) -> None:
    """替每筆排隊中的執行寫入 execution_queued（前面還有幾筆），讓排隊畫面會前進。

    傳入 session 時在該交易內寫入（由呼叫端 commit），否則自行開啟 session。
    """
    if session is None:
        async with core_db.AsyncSessionLocal() as own_session:
            await emit_queue_positions(own_session)
            await own_session.commit()
        return

    result = await session.execute(
        select(ExecutionRecord.id)
        .where(ExecutionRecord.status == "pending")
        .order_by(ExecutionRecord.priority.desc(), ExecutionRecord.queued_at, ExecutionRecord.created_at)
    )
    for ahead, execution_id in enumerate(result.scalars().all()):
        session.add(ExecutionEvent(
            execution_id=execution_id,
            event="execution_queued",
            payload={
                "event": "execution_queued",
                "execution_id": execution_id,
                "status": "pending",
                "ahead": ahead,
            },
        ))


async def run_execution(record: ExecutionRecord, release_environment: Optional[Callable[[str], None]] = None) -> None:
    """依 execution_type 交給既有的執行本體；參數全部來自觸發當下存入的 params。"""
    from src.services.execution_service import ExecutionService

    params = record.params or {}
    routes = params.get("case_environments")
    profile = {"environment_profile": params["environment_profile"]} if "environment_profile" in params else {}
    if record.execution_type == "trial_run":
        await ExecutionService._execute_trial_bg(
            record.id,
            record.source_case_id,
            rf_code=params.get("rf_code"),
            case_name=params.get("case_name"),
            environment_id=params.get("environment_id"),
            case_environments=routes,
            release_environment=release_environment,
            **profile,
        )
    else:
        workflow = {"workflow_outputs": params["workflow_outputs"]} if "workflow_outputs" in params else {}
        if "workflow_reconciliation" in params:
            workflow["workflow_reconciliation"] = params["workflow_reconciliation"]
        await ExecutionService._execute_all_cases_bg(
            record.id,
            list(params.get("case_ids") or []),
            int(params.get("concurrency") or 1),
            params.get("environment_overrides") or {},
            case_environments=routes,
            release_environment=release_environment,
            **workflow,
            **profile,
        )


async def _mark_error(execution_id: str, message: str) -> None:
    async with core_db.AsyncSessionLocal() as session:
        await session.execute(
            update(ExecutionRecord)
            .where(ExecutionRecord.id == execution_id, ExecutionRecord.status == "running")
            .values(status="error", finished_at=datetime.now())
        )
        await session.commit()
    await EventSink(execution_id).emit({
        "event": "execution_error",
        "execution_id": execution_id,
        "message": message,
        "__done__": True,
    })


async def _heartbeat(execution_id: str) -> None:
    while True:
        await asyncio.sleep(_HEARTBEAT_SEC)
        try:
            async with core_db.AsyncSessionLocal() as session:
                await session.execute(
                    update(ExecutionRecord)
                    .where(ExecutionRecord.id == execution_id)
                    .values(heartbeat_at=datetime.now())
                )
                await session.commit()
        except Exception:
            logger.exception("Heartbeat update failed for %s", execution_id)


class ExecutionWorker:
    def __init__(self, max_concurrent: int) -> None:
        self._max_concurrent = max(1, max_concurrent)
        self._active: Counter[str] = Counter()
        self._wake = asyncio.Event()
        self._loop_task: Optional[asyncio.Task] = None
        self._jobs: dict[str, tuple[asyncio.Task, ExecutionControl]] = {}

    @property
    def running(self) -> bool:
        return self._loop_task is not None and not self._loop_task.done()

    def start(self) -> None:
        if not self.running:
            self._loop_task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        tasks = [task for task, _ in self._jobs.values()]
        if self._loop_task is not None:
            tasks.append(self._loop_task)
        for task in tasks:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._loop_task = None
        self._jobs.clear()
        self._active.clear()

    def notify(self) -> None:
        """有新的 pending 執行時呼叫，讓 worker 不必等到下一次輪詢。"""
        self._wake.set()

    def request_cancellation(self, execution_id: str) -> Optional[tuple[asyncio.Task, ExecutionControl]]:
        active = self._jobs.get(execution_id)
        if active is None:
            return None
        task, control = active
        if task.done() or control.unmanaged_processes or control.cancellation_unconfirmed:
            return None
        if not control.requested:
            control.requested = True
            task.cancel()
        return active

    async def _loop(self) -> None:
        while True:
            # 先清除喚醒旗標再領取，領取之後才到的 notify() 不會被漏掉
            self._wake.clear()
            try:
                record = await claim_next_pending(self._active, self._max_concurrent)
            except Exception:
                logger.exception("Claiming next execution failed")
                record = None
            if record is None:
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=_IDLE_POLL_SEC)
                except asyncio.TimeoutError:
                    pass
                continue

            required = _required_environments(record.params["case_environments"])
            self._active.update(required)
            control = ExecutionControl()
            job = asyncio.create_task(self._run(record, required, control))
            self._jobs[record.id] = (job, control)
            job.add_done_callback(
                lambda _task, execution_id=record.id, reserved=required: self._finish(execution_id, reserved)
            )
            try:
                await emit_queue_positions()
            except Exception:
                logger.exception("Updating queue positions failed")

    def _release(self, reserved: set[str], env_id: str) -> None:
        if env_id in reserved:
            reserved.remove(env_id)
            self._active[env_id] -= 1
            if not self._active[env_id]:
                del self._active[env_id]
            self._wake.set()

    def _finish(self, execution_id: str, reserved: set[str]) -> None:
        self._jobs.pop(execution_id, None)
        for env_id in tuple(reserved):
            self._release(reserved, env_id)

    async def _run(self, record: ExecutionRecord, reserved: set[str], control: ExecutionControl) -> None:
        heartbeat = asyncio.create_task(_heartbeat(record.id))
        context = execution_control.set(control)
        try:
            await run_execution(record, release_environment=lambda env_id: self._release(reserved, env_id))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Execution %s failed in worker", record.id)
            try:
                await _mark_error(record.id, f"執行失敗：{exc}")
            except Exception:
                logger.exception("Marking execution %s as error failed", record.id)
        finally:
            execution_control.reset(context)
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)


_worker: Optional[ExecutionWorker] = None


def get_worker() -> ExecutionWorker:
    global _worker
    if _worker is None:
        from src.core.config import get_settings
        _worker = ExecutionWorker(get_settings().execution_max_concurrent)
    return _worker
