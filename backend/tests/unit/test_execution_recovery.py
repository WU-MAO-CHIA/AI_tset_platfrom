"""執行復原與過期試跑清理。"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import src.core.database as core_db
import src.main as main_module
from src.execution.recovery import TERMINAL_STATUSES, mark_interrupted_executions
from src.models.base import Base
from src.models.execution_event import ExecutionEvent
from src.models.execution_record import ExecutionRecord


@pytest.fixture
async def maker():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await session.execute(text(
            "INSERT INTO test_cases (id, case_number, name, main_steps, created_by, version, is_deleted)"
            " VALUES ('case-1', 'TC-001', 'c', '', 'u', 1, 0)"
        ))
        for exec_id, status in [
            ("run-1", "running"), ("run-2", "running"),
            ("pend-1", "pending"), ("done-1", "completed"),
        ]:
            await session.execute(text(
                "INSERT INTO execution_records (id, source_case_id, execution_type, status,"
                " parallel_mode, max_workers, passed_count, failed_count, total_count, priority)"
                f" VALUES ('{exec_id}', 'case-1', 'trial_run', '{status}', 0, 1, 0, 0, 1, 0)"
            ))
        await session.commit()
    yield maker
    await engine.dispose()


async def _statuses(maker) -> dict[str, str]:
    async with maker() as session:
        rows = await session.execute(select(ExecutionRecord.id, ExecutionRecord.status))
        return dict(rows.all())


async def test_running_becomes_interrupted_others_untouched(maker):
    async with maker() as session:
        count = await mark_interrupted_executions(session)

    assert count == 2
    assert await _statuses(maker) == {
        "run-1": "interrupted", "run-2": "interrupted",
        "pend-1": "pending", "done-1": "completed",
    }
    async with maker() as session:
        record = await session.get(ExecutionRecord, "run-1")
        assert record.finished_at is not None


async def test_writes_done_event_per_interrupted_execution(maker):
    async with maker() as session:
        await mark_interrupted_executions(session)
        events = (await session.execute(select(ExecutionEvent))).scalars().all()

    assert sorted(e.execution_id for e in events) == ["run-1", "run-2"]
    for e in events:
        assert e.event == "execution_interrupted"
        assert e.payload["status"] == "interrupted"
        assert e.payload["__done__"] is True


async def test_second_run_is_noop(maker):
    async with maker() as session:
        await mark_interrupted_executions(session)
    async with maker() as session:
        assert await mark_interrupted_executions(session) == 0


async def test_startup_hook_uses_session_factory(maker, monkeypatch):
    monkeypatch.setattr(core_db, "AsyncSessionLocal", maker)
    await main_module._recover_executions()
    assert (await _statuses(maker))["run-1"] == "interrupted"


@pytest.mark.parametrize("enabled", [True, False])
async def test_lifespan_manages_background_services(isolated_app, monkeypatch, enabled):
    from src.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "schedule_enabled", enabled)
    monkeypatch.setattr(settings, "runner_health_check_enabled", enabled)
    worker, scheduler, monitor = (Mock(stop=AsyncMock()) for _ in range(3))
    monkeypatch.setattr("src.execution.worker.get_worker", lambda: worker)
    monkeypatch.setattr("src.scheduling.runner.get_schedule_runner", lambda: scheduler)
    monkeypatch.setattr("src.services.runner_environment_service.get_health_monitor", lambda: monitor)
    monkeypatch.setattr("src.services.notification_service.webhook_enabled", lambda: enabled)
    tasks = []

    async def background_loop():
        tasks.append(asyncio.current_task())
        await asyncio.Event().wait()

    monkeypatch.setattr(main_module, "_cleanup_execution_artifacts", background_loop)
    monkeypatch.setattr("src.services.notification_service.notification_loop", background_loop)
    app = main_module.app
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)  # 讓剛建立的背景工作進入等待狀態
        worker.start.assert_called_once()
        assert scheduler.start.called == monitor.start.called == enabled
        assert len(tasks) == (2 if enabled else 1)

    worker.stop.assert_awaited_once()
    assert scheduler.stop.await_count == monitor.stop.await_count == int(enabled)
    assert all(task.cancelled() for task in tasks)


async def test_startup_hook_swallows_errors(monkeypatch):
    def broken_factory():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(core_db, "AsyncSessionLocal", broken_factory)
    await main_module._recover_executions()  # 不可讓服務啟動失敗


def test_interrupted_is_terminal():
    assert "interrupted" in TERMINAL_STATUSES
    assert "running" not in TERMINAL_STATUSES and "pending" not in TERMINAL_STATUSES


async def test_trial_retention_purges_only_old_terminal_trials(isolated_app):
    from src.core.config import get_settings
    from src.models.case_result import CaseResult
    from src.models.execution_media import ExecutionMedia
    from src.models.test_case import TestCase
    from src.models.test_checklist import TestChecklist

    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    old = cutoff - timedelta(days=1)
    async with isolated_app() as session:
        case = TestCase(case_number="retention-001", name="Retention", main_steps="1", created_by="admin")
        checklist = TestChecklist(name="Retention", created_by="admin")
        session.add_all([case, checklist])
        await session.flush()
        session.add_all([
            ExecutionRecord(id="old-trial", source_case_id=case.id, execution_type="trial_run", status="failed", created_at=old),
            ExecutionRecord(id="old-active", source_case_id=case.id, execution_type="trial_run", status="running", created_at=old),
            ExecutionRecord(
                id="old-checklist", checklist_id=checklist.id, execution_type="checklist",
                status="completed", created_at=old, finished_at=old,
            ),
            ExecutionRecord(
                id="at-cutoff", checklist_id=checklist.id, execution_type="checklist",
                status="completed", created_at=old, finished_at=cutoff,
            ),
        ])
        await session.flush()
        session.add(CaseResult(
            id="expired-case", execution_id="old-trial", test_case_id=case.id, case_version=1, status="failed",
            media=[ExecutionMedia(id="expired-media", media_type="screenshot")],
        ))
        session.add(CaseResult(
            id="checklist-case", execution_id="old-checklist", test_case_id=case.id, case_version=1, status="passed",
            media=[ExecutionMedia(id="checklist-media", media_type="screenshot")],
        ))
        await session.commit()

    settings = get_settings()
    roots = (Path(settings.execution_reports_dir), Path(settings.media_root) / "results")
    for root in roots:
        for execution_id in ("old-trial", "old-active", "old-checklist", "at-cutoff"):
            path = root / execution_id
            path.mkdir(parents=True)
            (path / "artifact.txt").write_text("test", encoding="utf-8")

    await main_module._purge_expired_trials(cutoff)
    await main_module._purge_expired_trials(cutoff)

    assert await _statuses(isolated_app) == {
        "old-trial": "deleted", "old-active": "running", "old-checklist": "completed",
        "at-cutoff": "completed",
    }
    async with isolated_app() as session:
        assert await session.get(CaseResult, "expired-case") is None
        assert await session.get(ExecutionMedia, "expired-media") is None
    for root in roots:
        assert not (root / "old-trial").exists()
        assert (root / "old-active").is_dir()
        assert (root / "old-checklist").is_dir()

    await main_module._purge_expired_checklist_reports(cutoff)

    async with isolated_app() as session:
        assert (await session.get(ExecutionRecord, "old-checklist")).status == "completed"
        assert (await session.get(CaseResult, "checklist-case")).status == "passed"
        assert await session.get(ExecutionMedia, "checklist-media") is None
    for root in roots:
        assert not (root / "old-checklist").exists()
        assert (root / "at-cutoff").is_dir()
        assert (root / "old-active").is_dir()
