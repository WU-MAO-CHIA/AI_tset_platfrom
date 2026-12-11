import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import database
from src.core.config import get_settings
from src.models.execution_record import ExecutionRecord
from src.models.notification_delivery import NotificationDelivery
from src.models.runner_environment import BUILTIN_ENVIRONMENT_ID, RunnerEnvironment
from src.repositories.app_setting_repo import AppSettingRepository


logger = logging.getLogger(__name__)
_RUNNER_STATE_KEY = "notification_runner_incidents"
_RUNNER_PROBLEMS = {"offline", "desktop_locked"}
_RETRY_INTERVALS = (30, 120, 600, 1800)


def webhook_enabled() -> bool:
    return bool(get_settings().notification_webhook_url.get_secret_value())


async def _enqueue(session: AsyncSession, event_id: str, event_type: str, payload: dict) -> None:
    if await session.get(NotificationDelivery, event_id) is not None:
        return
    now = datetime.now(timezone.utc)
    session.add(NotificationDelivery(
        id=event_id, event_type=event_type, created_at=now, next_attempt_at=now,
        payload={"event_id": event_id, "event": event_type, "occurred_at": now.isoformat(), **payload},
    ))


async def enqueue_execution_notice(session: AsyncSession, record: ExecutionRecord) -> None:
    if record.execution_type != "checklist" or not webhook_enabled():
        return
    settings = get_settings()
    statuses = {part.strip() for part in settings.notification_execution_statuses.split(",")}
    if record.status not in statuses:
        return
    report_path = f"/results/{record.id}"
    await _enqueue(session, f"execution:{record.id}:{record.status}", "checklist.finished", {
        "execution_id": record.id,
        "checklist_id": record.checklist_id,
        "schedule_id": record.schedule_id,
        "status": record.status,
        "passed": record.passed_count,
        "failed": record.failed_count,
        "total": record.total_count,
        "reconciliation_status": record.reconciliation.get("status") if record.reconciliation else None,
        "report_url": f"{settings.notification_public_base_url.rstrip('/')}{report_path}",
        "message": f"測試清單執行狀態 {record.status}，通過 {record.passed_count} / {record.total_count}",
    })


async def _collect_runner_notices(session: AsyncSession) -> None:
    from src.services.runner_environment_service import BUILTIN_ENVIRONMENT_NAME, get_health

    settings_repo = AppSettingRepository(session)
    previous = json.loads(await settings_repo.get_decrypted(_RUNNER_STATE_KEY) or "{}")
    environments = (await session.execute(
        select(RunnerEnvironment.id, RunnerEnvironment.name).where(RunnerEnvironment.enabled.is_(True))
    )).all()
    incidents = {}
    for env_id, name in [(BUILTIN_ENVIRONMENT_ID, BUILTIN_ENVIRONMENT_NAME), *environments]:
        status = get_health(env_id)["status"]
        if status == "unknown" and env_id in previous:
            incidents[env_id] = previous[env_id]
        if status not in _RUNNER_PROBLEMS:
            continue
        incidents[env_id] = status
        if previous.get(env_id) == status:
            continue
        await _enqueue(session, f"runner:{uuid4()}", "runner.problem", {
            "runner_id": env_id, "runner_name": name, "status": status,
            "message": f"執行環境 {name} 狀態 {status}",
        })
    if incidents != previous:
        await settings_repo.set(_RUNNER_STATE_KEY, json.dumps(incidents))


async def _send(client: httpx.AsyncClient, delivery: NotificationDelivery) -> str | None:
    settings = get_settings()
    body = json.dumps(delivery.payload, ensure_ascii=False, separators=(",", ":")).encode()
    headers = {"Content-Type": "application/json", "Idempotency-Key": delivery.id}
    secret = settings.notification_webhook_secret.get_secret_value()
    if secret:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers["X-Autotest-Signature"] = f"sha256={digest}"
    try:
        async with client.stream("POST", settings.notification_webhook_url.get_secret_value(),
                                 content=body, headers=headers) as response:
            if response.is_success:
                return None
            return f"HTTP {response.status_code}"
    except httpx.HTTPError:
        return "Webhook 無法連線或逾時"


async def deliver_notifications(client: httpx.AsyncClient) -> None:
    if not webhook_enabled():
        return
    async with database.AsyncSessionLocal() as session:
        await _collect_runner_notices(session)
        await session.commit()
        delivery_ids = (await session.scalars(select(NotificationDelivery.id).where(
            NotificationDelivery.status == "pending",
            NotificationDelivery.next_attempt_at <= datetime.now(timezone.utc),
        ).order_by(NotificationDelivery.next_attempt_at, NotificationDelivery.id).limit(10))).all()

    for delivery_id in delivery_ids:
        async with database.AsyncSessionLocal() as session:
            delivery = await session.get(NotificationDelivery, delivery_id)
        if delivery is None or delivery.status != "pending":
            continue
        error = await _send(client, delivery)
        async with database.AsyncSessionLocal() as session:
            delivery = await session.get(NotificationDelivery, delivery_id)
            if delivery is None:
                continue
            delivery.attempts += 1
            delivery.last_error = error
            delivery.next_attempt_at = None
            if error is None:
                delivery.status = "sent"
            elif delivery.attempts > len(_RETRY_INTERVALS):
                delivery.status = "failed"
            else:
                delay = _RETRY_INTERVALS[delivery.attempts - 1]
                delivery.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
            await session.commit()


async def notification_loop() -> None:
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        while True:
            try:
                await deliver_notifications(client)
            except Exception:
                logger.exception("Notification delivery cycle failed")
            await asyncio.sleep(10)
