import asyncio
import json
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.database import AsyncSessionLocal, get_db
from src.core.dependencies import (
    _user_from_token,
    get_current_user,
    get_current_user_header_or_cookie,
    require_editor_or_above,
)
from src.core.path_utils import safe_join
from src.execution.events import fetch_events_after, next_event_signal, notify_streams
from src.execution.recovery import TERMINAL_STATUSES
from src.execution.worker import emit_queue_positions, get_worker
from src.models.execution_event import ExecutionEvent
from src.models.case_result import CaseResult
from src.models.execution_record import ExecutionRecord
from src.repositories.execution_repo import ExecutionRepository
from src.services.report_service import ReportService
from src.services.schedule_service import ScheduleService

router = APIRouter(prefix="/executions", tags=["executions"])

_auth = [Depends(get_current_user)]
# 報告檔由前端 <iframe> 直接載入，無法帶 Bearer header，需同時接受 cookie
_auth_header_or_cookie = [Depends(get_current_user_header_or_cookie)]


class ExecutionResponse(BaseModel):
    id: str
    status: str
    checklist_id: Optional[str] = None
    source_case_id: Optional[str] = None
    parallel_mode: bool
    max_workers: int
    passed_count: int
    failed_count: int
    total_count: int
    # 排程觸發時才有值；排程已刪除時 schedule_name 為 null
    schedule_id: Optional[str] = None
    schedule_name: Optional[str] = None


class ExecutionMediaItem(BaseModel):
    id: str
    media_type: str
    file_path: Optional[str] = None
    step_index: Optional[int] = None


class DataIterationItem(BaseModel):
    row_number: int
    status: str
    elapsed_ms: int
    report_path: str | None = None


class CaseResultItem(BaseModel):
    id: str
    test_case_id: str
    case_number: str
    case_name: str
    status: str
    elapsed_ms: Optional[int] = None
    failure_message: Optional[str] = None
    runner_environment_name: Optional[str] = None
    data_iterations: list[DataIterationItem] | None = None
    media: list[ExecutionMediaItem]


class ExecutionResultsResponse(BaseModel):
    items: list[CaseResultItem]
    total: int


class RfReportStatusResponse(BaseModel):
    available: bool


@router.get("/{execution_id}", response_model=ExecutionResponse, dependencies=_auth)
async def get_execution(execution_id: str, db: AsyncSession = Depends(get_db)):
    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    schedule_names = await ScheduleService(db).names_by_id({record.schedule_id})
    return {
        "id": record.id,
        "status": record.status,
        "checklist_id": record.checklist_id,
        "source_case_id": record.source_case_id,
        "parallel_mode": record.parallel_mode,
        "max_workers": record.max_workers,
        "passed_count": record.passed_count,
        "failed_count": record.failed_count,
        "total_count": record.total_count,
        "schedule_id": record.schedule_id,
        "schedule_name": schedule_names.get(record.schedule_id),
    }


@router.post(
    "/{execution_id}/cancel",
    response_model=ExecutionResponse,
    dependencies=[Depends(require_editor_or_above)],
)
async def cancel_execution(execution_id: str, db: AsyncSession = Depends(get_db)):
    final_status = "cancelled"
    event_name = "execution_cancelled"
    message = "已取消排隊"
    result = await db.execute(
        update(ExecutionRecord)
        .where(ExecutionRecord.id == execution_id, ExecutionRecord.status == "pending")
        .values(status=final_status, finished_at=datetime.now())
    )
    if result.rowcount == 0:
        # SQLite 的 UPDATE 即使沒命中，也要先釋放交易再等待執行緒停止。
        await db.rollback()
        record = await ExecutionRepository(db).get(execution_id)
        if record is None:
            raise HTTPException(status_code=404, detail={"error": "not_found"})
        status = record.status
        await db.rollback()
        cancellation = get_worker().request_cancellation(execution_id) if status == "running" else None
        if cancellation is None:
            raise HTTPException(
                status_code=409,
                detail={"error": "not_cancellable", "status": status, "message": "目前無法取消此執行"},
            )
        task, control = cancellation
        await asyncio.shield(asyncio.gather(task, return_exceptions=True))
        message = "已取消執行"
        if control.cancellation_unconfirmed:
            final_status = "interrupted"
            event_name = "execution_interrupted"
            message = "執行已中斷，Runner 未確認停止"
        result_count = select(func.count()).select_from(CaseResult).where(CaseResult.execution_id == execution_id)
        result = await db.execute(
            update(ExecutionRecord)
            .where(ExecutionRecord.id == execution_id, ExecutionRecord.status == "running")
            .values(
                status=final_status, finished_at=datetime.now(),
                passed_count=result_count.where(CaseResult.status == "passed").scalar_subquery(),
                failed_count=result_count.where(CaseResult.status != "passed").scalar_subquery(),
            )
        )
        if result.rowcount == 0:
            return await get_execution(execution_id, db)

    db.add(ExecutionEvent(
        execution_id=execution_id,
        event=event_name,
        payload={
            "event": event_name,
            "execution_id": execution_id,
            "status": final_status,
            "message": message,
            "__done__": True,
        },
    ))
    # 後面排隊的執行往前移一位
    await emit_queue_positions(db)
    from src.services.notification_service import enqueue_execution_notice

    record = await db.get(ExecutionRecord, execution_id, populate_existing=True)
    await enqueue_execution_notice(db, record)
    await db.commit()
    notify_streams(execution_id)
    return await get_execution(execution_id, db)


@router.get("/{execution_id}/results", response_model=ExecutionResultsResponse, dependencies=_auth)
async def get_execution_results(execution_id: str, db: AsyncSession = Depends(get_db)):
    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    return await _load_results(execution_id, db)


async def _load_results(execution_id: str, db: AsyncSession) -> dict:
    from sqlalchemy.orm import joinedload, selectinload

    result = await db.execute(
        select(CaseResult)
        .options(joinedload(CaseResult.test_case), selectinload(CaseResult.media))
        .where(CaseResult.execution_id == execution_id)
        .order_by(CaseResult.position)
    )
    case_results = result.unique().scalars().all()

    items = []
    for cr in case_results:
        media_items = [
            {"id": m.id, "media_type": m.media_type, "file_path": m.file_path, "step_index": m.step_index}
            for m in cr.media
        ]
        tc = cr.test_case
        items.append({
            "id": cr.id,
            "test_case_id": cr.test_case_id,
            "case_number": tc.case_number if tc else "",
            "case_name": tc.name if tc else "",
            "status": cr.status,
            "elapsed_ms": cr.elapsed_ms,
            "failure_message": cr.failure_message,
            "runner_environment_name": cr.runner_environment_name,
            "data_iterations": cr.data_iterations,
            "media": media_items,
        })

    return {"items": items, "total": len(items)}


_SSE_POLL_INTERVAL_SEC = 1.0


def _first_report_path(execution: ExecutionResponse, results: ExecutionResultsResponse) -> str | None:
    """依結果頁的預設選擇查找報告。只提供存在的相對路徑，下載時仍需驗證登入。"""
    number = results.items[0].case_number if results.items else ""
    use_case_dir = bool(number and not execution.source_case_id)
    candidates = [f"{number}/report.html"] if use_case_dir else ["report.html"]
    if use_case_dir and execution.parallel_mode:
        candidates.append("report.html")
    base = get_settings().execution_reports_dir
    for path in candidates:
        try:
            if safe_join(base, execution.id, path).is_file():
                return path
        except (ValueError, OSError):
            continue
    return None


async def _result_snapshot(execution_id: str) -> dict:
    """小型清單直接隨終態傳送，避免瀏覽器另外往返查詢。"""
    try:
        async with AsyncSessionLocal() as session:
            execution = ExecutionResponse(**await get_execution(execution_id, session))
            if execution.status not in TERMINAL_STATUSES or execution.total_count > 100:
                return {}
            results = ExecutionResultsResponse(**await _load_results(execution_id, session))
        snapshot = {"execution": execution.model_dump(), "items": results.model_dump()["items"]}
        path = await asyncio.to_thread(_first_report_path, execution, results)
        if path:
            snapshot["execution"]["first_report_path"] = path
        return snapshot
    except Exception:
        # 附帶資料失敗仍送出終態，前端會改由原有 API 查詢。
        logging.getLogger(__name__).exception("Cannot attach results for %s", execution_id)
        return {}


def _parse_last_event_id(value: str | None) -> int:
    try:
        return max(0, int(value)) if value else 0
    except ValueError:
        return 0


@router.get("/{execution_id}/stream", response_class=StreamingResponse)
async def stream_execution(
    execution_id: str,
    include_results: bool = False,
    access_token: str | None = Cookie(default=None),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    db: AsyncSession = Depends(get_db)
):
    # SSE 無法自訂 Authorization header，一律走 HttpOnly cookie（登入時寫入）。
    # 不再接受 ?token= query，避免 JWT 進 access log / browser history / Referer。
    if not access_token:
        raise HTTPException(status_code=401, detail="Token required")
    await _user_from_token(access_token, db)

    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    after_id = _parse_last_event_id(last_event_id)
    initial_status, total_cases = record.status, record.total_count
    # 串流可能持續數分鐘，先歸還驗證請求所用的連線。
    await db.rollback()

    async def encode(payload: dict) -> str:
        data = {key: value for key, value in payload.items() if key != "__done__"}
        if include_results and payload.get("__done__"):
            data.update(await _result_snapshot(execution_id))
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def event_generator():
        # 事件存在 execution_events（spec 003），每次連線從 Last-Event-ID 之後補送；
        # 新連線（重新整理頁面）會從頭重播，前端狀態因此能補齊。
        last_id = after_id
        if last_id == 0:
            yield await encode({"event": "execution_started", "execution_id": execution_id,
                                "status": initial_status, "total_cases": total_cases})

        idle_ticks = 0
        saw_terminal = False
        while True:
            # 先取得通知再讀 DB，避免查詢和等待之間遺漏新事件。
            signal = next_event_signal(execution_id)
            async with AsyncSessionLocal() as poll_session:
                events = await fetch_events_after(poll_session, execution_id, last_id)
                current = None if events else await ExecutionRepository(poll_session).get(execution_id)

            if events:
                idle_ticks = 0
                for ev in events:
                    last_id = ev.id
                    yield f"id: {ev.id}\n" + await encode(ev.payload)
                    if ev.payload.get("__done__"):
                        return
                continue

            if current is None:
                return
            if current.status in TERMINAL_STATUSES:
                if not saw_terminal:
                    # 狀態與最後幾筆事件可能在上一次查詢之後才寫入，再讀一次事件
                    saw_terminal = True
                    continue
                # 已結束卻沒有結束事件（例如空清單、spec 003 之前的舊記錄）
                yield await encode({
                    "event": "execution_completed", "execution_id": execution_id, "status": current.status,
                    "passed": current.passed_count, "failed": current.failed_count, "total": current.total_count,
                    "report_url": f"/api/v1/executions/{execution_id}/results", "__done__": True,
                })
                return

            idle_ticks += 1
            if idle_ticks % 15 == 0:
                yield ": keep-alive\n\n"
            try:
                await asyncio.wait_for(signal.wait(), timeout=_SSE_POLL_INTERVAL_SEC)
            except asyncio.TimeoutError:
                pass  # 保留定期查詢，補送其他行程或直接寫入 DB 的事件。

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{execution_id}/export", response_class=HTMLResponse, dependencies=_auth)
async def export_report(execution_id: str, db: AsyncSession = Depends(get_db)):
    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    from sqlalchemy.orm import joinedload, selectinload

    result = await db.execute(
        select(CaseResult)
        .options(joinedload(CaseResult.test_case), selectinload(CaseResult.media))
        .where(CaseResult.execution_id == execution_id)
        .order_by(CaseResult.position)
    )
    case_results = result.unique().scalars().all()

    case_result_dicts = []
    for cr in case_results:
        media_list = [
            {"media_type": m.media_type, "file_path": m.file_path, "step_index": m.step_index, "step_name": m.step_name}
            for m in cr.media
        ]
        case_result_dicts.append({
            "case_name": cr.test_case.name if cr.test_case else cr.test_case_id,
            "status": cr.status,
            "elapsed_ms": cr.elapsed_ms or 0,
            "failure_message": cr.failure_message,
            "media": media_list,
        })

    execution_data = {
        "id": record.id,
        "status": record.status,
        "passed_count": record.passed_count,
        "failed_count": record.failed_count,
        "total_count": record.total_count,
        "elapsed_ms": (
            int((record.finished_at - record.started_at).total_seconds() * 1000)
            if record.started_at and record.finished_at
            else 0
        ),
    }

    report_service = ReportService()
    settings = get_settings()

    def render_offline_report():
        report_service.embed_screenshots(
            case_result_dicts, execution_id, settings.execution_reports_dir, settings.media_root,
        )
        return report_service.export_report(execution_data, case_result_dicts)

    html_content = await asyncio.to_thread(render_offline_report)

    return HTMLResponse(
        content=html_content,
        headers={"Content-Disposition": f'attachment; filename="report-{execution_id}.html"'},
    )


RF_REPORT_CSP = "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox"


@router.get(
    "/{execution_id}/rf-report/{filename:path}",
    response_class=FileResponse,
    dependencies=_auth_header_or_cookie,
)
async def get_rf_report(execution_id: str, filename: str, db: AsyncSession = Depends(get_db)):
    settings = get_settings()
    # 先確認 execution 存在，避免任意檔案存在性 oracle。
    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail="報告尚未生成或不存在")
    try:
        file_path = safe_join(settings.execution_reports_dir, execution_id, filename)
    except ValueError:
        raise HTTPException(status_code=404, detail="報告尚未生成或不存在")
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="報告尚未生成或不存在")
    # RF log.html 可被腳本寫入任意 HTML（*HTML* 訊息）。以 CSP sandbox 讓報告跑在獨立的
    # opaque origin：腳本仍可執行（RF 報告需要 JS），但讀不到平台的 localStorage token 或呼叫 API。
    return FileResponse(str(file_path), headers={"Content-Security-Policy": RF_REPORT_CSP})



@router.get("/{execution_id}/rf-report-status", response_model=RfReportStatusResponse, dependencies=_auth)
async def get_rf_report_status(
    execution_id: str, filename: str = "report.html", db: AsyncSession = Depends(get_db)
):
    """Check whether an RF report file exists (lets the UI avoid iframing a 404 JSON)."""
    settings = get_settings()
    repo = ExecutionRepository(db)
    record = await repo.get(execution_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    try:
        file_path = safe_join(settings.execution_reports_dir, execution_id, filename)
    except ValueError:
        return {"available": False}
    return {"available": file_path.is_file()}
