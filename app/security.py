import hmac
from fastapi import Request, HTTPException
from .config import settings

def is_authenticated(request: Request) -> bool:
    return request.session.get("user") == settings.admin_username

def require_login(request: Request):
    if not is_authenticated(request):
        raise HTTPException(status_code=303, headers={"Location": "/login"})
