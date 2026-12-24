"""Protect Feishu application credentials with an external encryption key."""

from cryptography.fernet import InvalidToken

from .config import Settings
from .errors import ApiError
from .feishu_http import FeishuError
from .feishu_user_sync import FeishuContactClient


def seal_app_secret(settings: Settings, app_id: str, secret: str) -> bytes:
    cipher = settings.feishu_app_secret_cipher
    if cipher is None:
        raise ApiError(503, "feishu_secret_storage_unavailable", "Configure the Feishu secret key")
    try:
        FeishuContactClient(app_id, secret).tenant_token()
    except FeishuError as exc:
        if exc.code.startswith("feishu_"):
            raise ApiError(
                422, "feishu_credentials_rejected", "Feishu rejected the credentials"
            ) from None
        raise ApiError(
            503, "feishu_auth_unavailable", "Could not verify credentials with Feishu"
        ) from None
    return cipher.encrypt(f"{settings.feishu_tenant_key}\0{app_id}\0{secret}".encode())


def open_app_secret(settings: Settings, app_id: str, ciphertext: bytes) -> str:
    cipher = settings.feishu_app_secret_cipher
    prefix = f"{settings.feishu_tenant_key}\0{app_id}\0".encode()
    if cipher is not None:
        try:
            value = cipher.decrypt(ciphertext)
            if value.startswith(prefix):
                return value[len(prefix) :].decode()
        except (InvalidToken, UnicodeError):
            pass
    raise ApiError(503, "feishu_secret_storage_unavailable", "Feishu credentials cannot be read")
