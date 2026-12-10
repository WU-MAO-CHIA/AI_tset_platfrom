from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import get_db
from src.core.dependencies import require_admin
from src.models.notification_delivery import NotificationDelivery
from src.services.notification_service import webhook_enabled


router = APIRouter(prefix="/admin/notifications", tags=["notifications"], dependencies=[Depends(require_admin)])


@router.get("")
async def list_notifications(db: AsyncSession = Depends(get_db)):
    deliveries = await db.scalars(
        select(NotificationDelivery).order_by(NotificationDelivery.created_at.desc()).limit(50)
    )
    return {
        "enabled": webhook_enabled(),
        "items": [{
            "id": item.id,
            "event": item.event_type,
            "message": item.payload.get("message", ""),
            "status": item.status,
            "attempts": item.attempts,
            "created_at": item.payload.get("occurred_at"),
            "last_error": item.last_error,
        } for item in deliveries],
    }


@router.post("/{event_id}/retry")
async def retry_notification(event_id: str, db: AsyncSession = Depends(get_db)):
    from datetime import datetime, timezone

    if not webhook_enabled():
        raise HTTPException(status_code=409, detail="Webhook 尚未啟用")
    result = await db.execute(update(NotificationDelivery).where(
        NotificationDelivery.id == event_id, NotificationDelivery.status == "failed",
    ).values(status="pending", attempts=0, last_error=None, next_attempt_at=datetime.now(timezone.utc)))
    if not result.rowcount:
        raise HTTPException(status_code=409, detail="只有已停止重試的通知可重新排入佇列")
    return {"success": True}
