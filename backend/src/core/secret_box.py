"""加密存在 DB 的機密（例如執行環境的 runner token）。

優先使用 RUNNER_ENCRYPTION_KEY。未設定時沿用 JWT_SECRET_KEY 與原本的衍生方式。
"""
import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.core.config import get_settings


class SecretDecryptError(ValueError):
    """無法以目前的金鑰解開密文。"""


def _fernet() -> Fernet:
    settings = get_settings()
    secret = settings.runner_encryption_key
    material = secret.get_secret_value() if secret is not None else settings.jwt_secret_key
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"autotest-secret-box").derive(
        material.encode("utf-8")
    )
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise SecretDecryptError("secret cannot be decrypted") from exc
