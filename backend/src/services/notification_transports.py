import asyncio
import hashlib
import hmac
import json
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from uuid import NAMESPACE_URL, uuid5

import httpx

from src.core.config import Settings, get_settings
from src.models.notification_delivery import NotificationDelivery
from src.scheduling.timing import as_utc


def notifications_enabled() -> bool:
    settings = get_settings()
    if settings.notification_channel == "line":
        return bool(settings.notification_line_token.get_secret_value() and settings.notification_line_to)
    if settings.notification_channel == "email":
        return bool(settings.notification_smtp_host and settings.notification_email_from and settings.notification_email_to)
    return bool(settings.notification_webhook_url.get_secret_value())


def notification_text(payload: dict) -> str:
    text = payload["message"]
    link = payload.get("report_url")
    if link and link not in text:
        text += f"\n{link}"
    return text


def line_delivery_expired(delivery: NotificationDelivery) -> bool:
    return delivery.payload.get("channel") == "line" and (
        datetime.now(timezone.utc) - as_utc(delivery.created_at) >= timedelta(hours=24)
    )


def _send_email(settings: Settings, delivery: NotificationDelivery) -> None:
    message = EmailMessage()
    message["Subject"] = "AutoTest 執行通知"
    message["From"] = settings.notification_email_from
    message["To"] = settings.notification_email_to
    message["Message-ID"] = f"<{uuid5(NAMESPACE_URL, delivery.id)}@autotest>"
    message.set_content(notification_text(delivery.payload))
    context = ssl.create_default_context()
    server = settings.notification_smtp_host
    port = settings.notification_smtp_port
    use_ssl = settings.notification_smtp_security == "ssl"
    smtp = smtplib.SMTP_SSL(server, port or 465, timeout=8, context=context) if use_ssl else smtplib.SMTP(server, port or 587, timeout=8)
    with smtp:
        if not use_ssl:
            smtp.starttls(context=context)
        if settings.notification_smtp_username:
            smtp.login(settings.notification_smtp_username, settings.notification_smtp_password.get_secret_value())
        smtp.send_message(message)


def _request(settings: Settings, delivery: NotificationDelivery) -> tuple[str, dict, bytes]:
    channel = settings.notification_channel
    url = settings.notification_webhook_url.get_secret_value()
    headers = {"Content-Type": "application/json", "Idempotency-Key": delivery.id}
    payload = delivery.payload
    if channel == "slack":
        payload = {"text": notification_text(payload), "unfurl_links": False, "unfurl_media": False}
    elif channel == "teams":
        payload = {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None,
            "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                        "version": "1.2", "body": [{"type": "TextBlock", "text": notification_text(payload), "wrap": True}]},
        }]}
    elif channel == "line":
        url = "https://api.line.me/v2/bot/message/push"
        headers["Authorization"] = f"Bearer {settings.notification_line_token.get_secret_value()}"
        headers["X-Line-Retry-Key"] = str(uuid5(NAMESPACE_URL, delivery.id))
        payload = {"to": settings.notification_line_to,
                   "messages": [{"type": "text", "text": notification_text(payload)[:2400]}]}
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    secret = settings.notification_webhook_secret.get_secret_value()
    if channel == "webhook" and secret:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers["X-Autotest-Signature"] = f"sha256={digest}"
    return url, headers, body


async def send_notification(client: httpx.AsyncClient, delivery: NotificationDelivery) -> str | None:
    settings = get_settings()
    if delivery.payload.get("channel", "webhook") != settings.notification_channel:
        return "通知已設定使用其他管道"
    if line_delivery_expired(delivery):
        return "已超過 LINE 重試期限"
    if settings.notification_channel == "email":
        try:
            await asyncio.to_thread(_send_email, settings, delivery)
        except (OSError, ValueError, smtplib.SMTPException):
            return "SMTP 投遞失敗"
        return None

    url, headers, body = _request(settings, delivery)
    try:
        async with client.stream("POST", url, content=body, headers=headers) as response:
            already_sent = (settings.notification_channel == "line" and response.status_code == 409
                            and response.headers.get("X-Line-Accepted-Request-Id"))
            if response.is_success or already_sent:
                return None
            return f"HTTP {response.status_code}"
    except (httpx.HTTPError, httpx.InvalidURL):
        return "通知管道無法連線或逾時"
