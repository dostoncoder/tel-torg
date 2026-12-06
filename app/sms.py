import asyncio
import re
from aiohttp import ClientSession, FormData

from .config import settings

BASE_URL = "https://notify.eskiz.uz/api"
_token = None
_token_lock = asyncio.Lock()


def normalize_uz_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) != 12 or not digits.startswith("998"):
        raise ValueError("Hamkor telefon raqami +998XXXXXXXXX formatida bo‘lishi kerak")
    return digits


async def _get_token(session: ClientSession, force: bool = False) -> str:
    global _token
    async with _token_lock:
        if _token and not force:
            return _token
        if not settings.eskiz_email or not settings.eskiz_password:
            raise RuntimeError("ESKIZ_EMAIL va ESKIZ_PASSWORD Railway Variables bo‘limiga kiritilmagan")
        form = FormData()
        form.add_field("email", settings.eskiz_email)
        form.add_field("password", settings.eskiz_password)
        async with session.post(f"{BASE_URL}/auth/login", data=form) as response:
            payload = await response.json(content_type=None)
            if response.status >= 400:
                raise RuntimeError(f"Eskiz login xatosi: HTTP {response.status}")
        token = (payload.get("data") or {}).get("token") or payload.get("token")
        if not token:
            raise RuntimeError("Eskiz token qaytarmadi. SMS-shlyuz login/parolini tekshiring.")
        _token = token
        return _token


async def send_sms(phone: str, message: str) -> str:
    mobile_phone = normalize_uz_phone(phone)
    timeout = __import__("aiohttp").ClientTimeout(total=25)
    async with ClientSession(timeout=timeout) as session:
        for attempt in range(2):
            token = await _get_token(session, force=attempt == 1)
            form = FormData()
            form.add_field("mobile_phone", mobile_phone)
            form.add_field("message", message)
            form.add_field("from", settings.eskiz_from or "4546")
            async with session.post(
                f"{BASE_URL}/message/sms/send",
                data=form,
                headers={"Authorization": f"Bearer {token}"},
            ) as response:
                payload = await response.json(content_type=None)
                if response.status == 401 and attempt == 0:
                    continue
                if response.status >= 400:
                    raise RuntimeError(f"Eskiz SMS yuborish xatosi: HTTP {response.status}")
                request_id = payload.get("id")
                if not request_id:
                    raise RuntimeError(payload.get("message") or "Eskiz SMS so‘rovini qabul qilmadi")
                return str(request_id)
    raise RuntimeError("Eskiz SMS yuborilmadi")
