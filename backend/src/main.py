import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update

# Import all models to register them with SQLAlchemy mapper before any query
from src.models import test_case, test_data, media_attachment, test_checklist, checklist_item, execution_record, execution_event, execution_schedule, db_connection, automation_code, case_result, execution_media, case_chat_message, robot_script, user, system_category, app_setting, runner_environment  # noqa: F401
from src.models.case_result import CaseResult
from src.models.execution_event import ExecutionEvent
from src.models.execution_media import ExecutionMedia
from src.models.execution_record import ExecutionRecord
from src.services.case_ai_policy import CaseAIUnavailable

logger = logging.getLogger(__name__)

app = FastAPI(title="AutoTest Platform", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["X-Access-Token"],
)


_NO_RENEW_PATHS = ("/api/v1/auth/login", "/api/v1/auth/logout")


@app.middleware("http")
async def sliding_session_middleware(request: Request, call_next):
    """通過驗證的 API 請求在 token 接近到期時續發。"""
    from src.core.config import get_settings
    from src.core.security import JWTError
    from src.core.security import create_access_token, decode_token
    from src.services.auth_service import set_auth_cookie

    response = await call_next(request)
    path = request.url.path
    if response.status_code >= 400 or not path.startswith("/api/") or path in _NO_RENEW_PATHS:
        return response
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get("access_token")
    if not token:
        return response
    try:
        payload = decode_token(token)
    except JWTError:
        return response
    if not payload.get("sub") or not isinstance(payload.get("exp"), (int, float)):
        return response
    remaining = payload["exp"] - datetime.now(timezone.utc).timestamp()
    renewal_window = min(120, get_settings().jwt_expire_minutes * 30)
    if not 0 < remaining <= renewal_window:
        return response
    new_token = create_access_token(
        sub=payload["sub"], role=payload.get("role"), token_version=payload.get("tv", 0)
    )
    response.headers["X-Access-Token"] = new_token
    set_auth_cookie(response, new_token)
    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """最小安全標頭（不依賴額外套件）。iframe 需同源顯示 RF 報告，故用 SAMEORIGIN。"""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(CaseAIUnavailable)
async def case_ai_unavailable_handler(request: Request, exc: CaseAIUnavailable) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": "validation_error", "message": str(exc)})


@app.exception_handler(Exception)
async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"error": "internal_server_error", "message": "An unexpected error occurred"},
    )


async def _purge_expired_trials(cutoff: datetime) -> None:
    from src.core.database import AsyncSessionLocal
    from src.execution.recovery import TERMINAL_STATUSES

    expired = (
        ExecutionRecord.execution_type == "trial_run",
        ExecutionRecord.created_at < cutoff,
        ExecutionRecord.status.in_((*TERMINAL_STATUSES, "deleted")),
    )
    expired_ids = select(ExecutionRecord.id).where(*expired)
    expired_cases = select(CaseResult.id).where(CaseResult.execution_id.in_(expired_ids))
    async with AsyncSessionLocal() as session:
        execution_ids = (await session.scalars(expired_ids)).all()
        await session.execute(delete(ExecutionMedia).where(ExecutionMedia.case_result_id.in_(expired_cases)))
        await session.execute(delete(CaseResult).where(CaseResult.execution_id.in_(expired_ids)))
        await session.execute(update(ExecutionRecord).where(*expired).values(status="deleted"))
        await session.execute(delete(ExecutionEvent).where(ExecutionEvent.created_at < cutoff))
        await session.commit()

    await asyncio.to_thread(_remove_execution_artifacts, set(execution_ids))


async def _purge_expired_checklist_reports(cutoff: datetime) -> None:
    from src.core.database import AsyncSessionLocal
    from src.execution.recovery import TERMINAL_STATUSES

    expired_ids = select(ExecutionRecord.id).where(
        ExecutionRecord.execution_type == "checklist",
        ExecutionRecord.status.in_(TERMINAL_STATUSES),
        ExecutionRecord.finished_at < cutoff,
    )
    expired_cases = select(CaseResult.id).where(CaseResult.execution_id.in_(expired_ids))
    async with AsyncSessionLocal() as session:
        execution_ids = (await session.scalars(expired_ids)).all()
        await session.execute(delete(ExecutionMedia).where(ExecutionMedia.case_result_id.in_(expired_cases)))
        await session.commit()

    await asyncio.to_thread(_remove_execution_artifacts, set(execution_ids))


def _remove_execution_artifacts(execution_ids: set[str]) -> None:
    from pathlib import Path
    from shutil import rmtree
    from src.core.config import get_settings

    if not execution_ids:
        return
    settings = get_settings()
    roots = (Path(settings.execution_reports_dir), Path(settings.media_root) / "results")
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.iterdir():
            if path.name not in execution_ids or path.is_symlink() or not path.is_dir():
                continue
            try:
                rmtree(path)
            except FileNotFoundError:
                continue
            except OSError:
                logger.exception("Unable to remove expired artifacts for %s", path.name)


async def _cleanup_execution_artifacts() -> None:
    """每日清理過期試跑與設有保留期限的清單報告。"""
    from src.core.config import get_settings

    while True:
        now = datetime.now(timezone.utc)
        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        await asyncio.sleep((next_midnight - now).total_seconds())
        now = datetime.now(timezone.utc)
        try:
            await _purge_expired_trials(now - timedelta(days=30))
        except Exception:
            logger.exception("Trial run cleanup failed")
        retention = get_settings().checklist_report_retention_days
        if retention is not None:
            try:
                await _purge_expired_checklist_reports(now - timedelta(days=retention))
            except Exception:
                logger.exception("Checklist report cleanup failed")


@app.on_event("startup")
async def startup_event() -> None:
    import os
    from src.core.config import get_settings
    settings = get_settings()
    os.makedirs(settings.execution_reports_dir, exist_ok=True)
    # 啟動期弱配置檢查：prod 直接拒絕啟動，dev/test 僅警告（避免誤傷本地開發）。
    if settings.app_env == "prod":
        if settings.is_default_secret():
            raise RuntimeError("Refusing to start in prod with a default or example JWT_SECRET_KEY (generate one with: openssl rand -hex 32)")
        if settings.is_default_admin_password():
            raise RuntimeError("Refusing to start in prod with default ADMIN_PASSWORD")
    else:
        if settings.is_default_secret():
            logger.warning("Using a default or example JWT_SECRET_KEY — set a strong value via .env for any shared deployment")
        if settings.is_default_admin_password():
            logger.warning("Using default ADMIN_PASSWORD — change it via .env")
    await _recover_executions()
    # 恢復程序之後才開啟 worker：重啟前的 running 已標為 interrupted，pending 會依序被領取
    from src.execution.worker import get_worker
    get_worker().start()
    # 排程只負責在時間到時排入佇列（spec 004），實際執行仍由上面的 worker 處理
    if settings.schedule_enabled:
        from src.scheduling.runner import get_schedule_runner
        get_schedule_runner().start()
    if settings.runner_health_check_enabled:
        from src.services.runner_environment_service import get_health_monitor
        get_health_monitor().start()
    from src.services.notification_service import notification_loop
    from src.services.notification_transports import notifications_enabled
    if notifications_enabled():
        app.state.notification_task = asyncio.create_task(notification_loop())
    asyncio.create_task(_cleanup_execution_artifacts())


@app.on_event("shutdown")
async def shutdown_event() -> None:
    from src.execution.worker import get_worker
    from src.scheduling.runner import get_schedule_runner
    from src.services.runner_environment_service import get_health_monitor
    notification_task = getattr(app.state, "notification_task", None)
    if notification_task is not None:
        notification_task.cancel()
        await asyncio.gather(notification_task, return_exceptions=True)
        app.state.notification_task = None
    await get_health_monitor().stop()
    await get_schedule_runner().stop()
    await get_worker().stop()


async def _recover_executions() -> None:
    from src.core.database import AsyncSessionLocal
    from src.execution.recovery import mark_interrupted_executions
    try:
        async with AsyncSessionLocal() as session:
            await mark_interrupted_executions(session)
    except Exception:
        # 恢復失敗不應阻止服務啟動（例如 migration 尚未套用）
        logger.exception("Execution recovery on startup failed")


class HealthResponse(BaseModel):
    status: str


@app.get("/health", response_model=HealthResponse)
async def health_check():
    return {"status": "ok"}


from src.api.auth import router as auth_router  # noqa: E402
from src.api.admin import router as admin_router  # noqa: E402
from src.api.cases import router as cases_router  # noqa: E402
from src.api.ci import admin_router as ci_admin_router, router as ci_router  # noqa: E402
from src.api.checklist_workflow import router as checklist_workflow_router  # noqa: E402
from src.api.checklist_templates import router as checklist_templates_router  # noqa: E402
from src.api.checklists import router as checklists_router  # noqa: E402
from src.api.db_connections import router as db_connections_router  # noqa: E402
from src.api.db_test_data import router as db_test_data_router  # noqa: E402
from src.api.executions import router as executions_router  # noqa: E402
from src.api.media import router as media_router  # noqa: E402
from src.api.notifications import router as notifications_router  # noqa: E402
from src.api.robot_package import router as robot_package_router  # noqa: E402
from src.api.robot_script_revisions import router as script_revisions_router  # noqa: E402
from src.api.test_assets import router as test_assets_router  # noqa: E402
from src.api.llm_models import router as llm_models_router  # noqa: E402
from src.api.schedules import router as schedules_router  # noqa: E402
from src.api.dashboard import router as dashboard_router  # noqa: E402
from src.api.internal import router as internal_router  # noqa: E402
from src.api.runner_environments import router as runner_environments_router  # noqa: E402

app.include_router(auth_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(dashboard_router, prefix="/api/v1")
app.include_router(cases_router, prefix="/api/v1")
app.include_router(ci_router, prefix="/api/v1")
app.include_router(ci_admin_router, prefix="/api/v1")
app.include_router(checklists_router, prefix="/api/v1")
app.include_router(checklist_workflow_router, prefix="/api/v1")
app.include_router(checklist_templates_router, prefix="/api/v1")
app.include_router(db_connections_router, prefix="/api/v1")
app.include_router(db_test_data_router, prefix="/api/v1")
app.include_router(executions_router, prefix="/api/v1")
app.include_router(media_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(robot_package_router, prefix="/api/v1")
app.include_router(script_revisions_router, prefix="/api/v1")
app.include_router(test_assets_router, prefix="/api/v1")
app.include_router(llm_models_router, prefix="/api/v1")
app.include_router(schedules_router, prefix="/api/v1")
app.include_router(internal_router, prefix="/api/v1")
app.include_router(runner_environments_router, prefix="/api/v1")
