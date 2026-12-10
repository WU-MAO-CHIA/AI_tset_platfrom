from datetime import datetime, timedelta, timezone
import uuid
from hashlib import sha256

import bcrypt
import jwt
from jwt import PyJWTError as JWTError  # noqa: F401  呼叫端統一由此匯入
from fastapi.security import OAuth2PasswordBearer

from src.core.config import get_settings

settings = get_settings()

ALGORITHM = "HS256"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def create_access_token(sub: str, role: str, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": sub, "role": role, "tv": token_version, "iat": now, "jti": uuid.uuid4().hex, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def renew_access_token(token: str, claims: dict, renewal_window: int) -> tuple[str, datetime]:
    """請求使用同一張即將到期的權杖時，簽出相同的新權杖。"""
    issued_at = int(claims["exp"]) - renewal_window
    expires_at = datetime.fromtimestamp(issued_at, timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": claims["sub"],
        "role": claims.get("role"),
        "tv": claims.get("tv", 0),
        "iat": issued_at,
        "jti": sha256(token.encode("utf-8")).hexdigest(),
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM), expires_at


CAPTCHA_SCOPE = "captcha"


def create_captcha_token(minutes: int = 20) -> str:
    """給 robot 子程序的短期 token：只能呼叫驗證碼解碼 API，沒有 sub，不能當登入 token 用。"""
    now = datetime.now(timezone.utc)
    payload = {"scope": CAPTCHA_SCOPE, "iat": now, "jti": uuid.uuid4().hex, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[ALGORITHM])


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())
