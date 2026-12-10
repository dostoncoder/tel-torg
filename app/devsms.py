"""DevSMS notifications for partner stock-in events.

SMS is disabled by default. Enable only after the provider approves the exact
message template and sender ID, then configure the Railway environment.
"""
import json
import logging
import os
import urllib.error
import urllib.request
import uuid

logger = logging.getLogger(__name__)
API_URL = "https://devsms.uz/api/v1/sms"


def send_incoming_stock_sms(partner, movement) -> bool:
    """Send one idempotent SMS for an IN movement; never raise to caller."""
    if movement.movement_type != "IN":
        return False

    token = os.getenv("DEVSMS_API_TOKEN", "").strip()
    enabled = os.getenv("DEVSMS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    message = os.getenv("DEVSMS_MESSAGE", "").strip()
    phone = (getattr(partner, "phone", "") or "").strip()
    sender = os.getenv("DEVSMS_SENDER", "").strip()

    # Require explicit enablement and a provider-approved exact template.
    if not enabled or not token or not message or not phone:
        return False

    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) != 12 or not digits.startswith("998"):
        logger.warning(
            "DevSMS skipped: invalid Uzbekistan phone (partner_id=%s)",
            getattr(partner, "id", None),
        )
        return False

    payload = {"phone": digits, "message": message}
    if sender:
        payload["from"] = sender

    # DevSMS requires UUID format. UUID5 makes the key stable for this movement.
    movement_id = str(getattr(movement, "id", ""))
    idempotency_key = str(
        uuid.uuid5(uuid.NAMESPACE_URL, f"tel-torg-stock-in-{movement_id}")
    )

    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Idempotency-Key": idempotency_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
            return 200 <= response.status < 300 and result.get("success") is True
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        # Never log the token, phone, or message body.
        logger.warning(
            "DevSMS request failed for movement_id=%s: %s",
            movement_id,
            type(exc).__name__,
        )
        return False
    except Exception as exc:
        logger.warning(
            "DevSMS unexpected failure for movement_id=%s: %s",
            movement_id,
            type(exc).__name__,
        )
        return False
