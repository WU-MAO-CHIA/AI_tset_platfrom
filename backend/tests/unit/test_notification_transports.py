import json
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import SecretStr

from src.core.config import get_settings
from src.models.notification_delivery import NotificationDelivery
from src.services import notification_transports as transports


def delivery(channel: str) -> NotificationDelivery:
    return NotificationDelivery(
        id="execution:sample:failed", created_at=datetime.now(timezone.utc), event_type="checklist.finished",
        payload={"channel": channel, "message": "Test failed", "report_url": "https://autotest.example.test/results/sample"},
    )


@pytest.mark.parametrize("channel", ["webhook", "slack", "teams", "line"])
async def test_notification_provider_payload_and_line_deduplication(monkeypatch, channel):
    settings = get_settings()
    monkeypatch.setattr(settings, "notification_channel", channel)
    monkeypatch.setattr(settings, "notification_webhook_url", SecretStr("https://webhook.example.test/notify"))
    monkeypatch.setattr(settings, "notification_webhook_secret", SecretStr("a-signing-key"))
    monkeypatch.setattr(settings, "notification_line_token", SecretStr("line-test-token"))
    monkeypatch.setattr(settings, "notification_line_to", "U123")
    requests = []

    def receive(request):
        requests.append(request)
        if channel == "line" and len(requests) > 1:
            return httpx.Response(409, headers={"X-Line-Accepted-Request-Id": "accepted"})
        return httpx.Response(200)

    event = delivery(channel)
    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as http:
        assert await transports.send_notification(http, event) is None
        assert await transports.send_notification(http, event) is None
    request = requests[0]
    body = json.loads(request.content)
    if channel == "webhook":
        assert body == event.payload
        assert request.headers["X-Autotest-Signature"].startswith("sha256=")
    elif channel == "slack":
        assert body["text"].startswith("Test failed\nhttps://")
    elif channel == "teams":
        assert body["attachments"][0]["content"]["body"][0]["text"].startswith("Test failed")
    else:
        assert request.url == "https://api.line.me/v2/bot/message/push"
        assert body["to"] == "U123"
        assert request.headers["X-Line-Retry-Key"] == requests[1].headers["X-Line-Retry-Key"]


async def test_notification_email_uses_starttls_and_configured_recipient(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "notification_channel", "email")
    monkeypatch.setattr(settings, "notification_smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "notification_email_from", "autotest@example.test")
    monkeypatch.setattr(settings, "notification_email_to", "qa@example.test")
    actions = []

    class SMTP:
        def __init__(self, host, port, timeout):
            actions.append((host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def starttls(self, context):
            actions.append(context.check_hostname)

        def send_message(self, message):
            actions.append(str(message["To"]))
            actions.append(message.get_content())

    monkeypatch.setattr(transports.smtplib, "SMTP", SMTP)
    async with httpx.AsyncClient() as client:
        assert await transports.send_notification(client, delivery("email")) is None
    assert actions[:3] == [("smtp.example.test", 587, 8), True, "qa@example.test"]
    assert "Test failed" in actions[3]
