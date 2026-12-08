from functools import lru_cache
import hashlib
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings

KEYRING_SERVICE = "anhtonton-studio"
KEYRING_USERNAME = "master-fernet-key"


@lru_cache
def _get_legacy_fernet():
    """Best-effort loader for legacy Fernet keys so existing local tokens migrate cleanly to plaintext."""
    try:
        from cryptography.fernet import Fernet
    except Exception:
        return None

    settings = get_settings()
    if settings.encryption_key:
        try:
            return Fernet(settings.encryption_key.encode("utf-8"))
        except Exception:
            return None

    try:
        import keyring
        from keyring.errors import KeyringError

        try:
            existing = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
            if existing:
                return Fernet(existing.encode("utf-8"))
        except KeyringError:
            return None
    except Exception:
        return None
    return None


def _try_decrypt_legacy_fernet(value: str) -> str:
    if not value or not value.startswith("gAAAAA"):
        return value
    fernet = _get_legacy_fernet()
    if fernet is None:
        return value
    try:
        return fernet.decrypt(value.encode("utf-8")).decode("utf-8")
    except Exception:
        return value


def encrypt_secret(plaintext: str) -> str:
    """Store secrets directly as plaintext for seamless personal multi-PC folder sync."""
    return plaintext


def decrypt_secret(stored_value: str) -> str:
    """Return plaintext directly; transparently decrypt legacy Fernet values if present."""
    if not stored_value:
        return ""
    return _try_decrypt_legacy_fernet(stored_value)


def mask_secret(value: str, visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    if not value:
        return ""
    if visible_prefix <= 0 and visible_suffix <= 0:
        return "*" * len(value)
    if len(value) <= visible_prefix + visible_suffix:
        return "*" * len(value)
    prefix = value[:visible_prefix] if visible_prefix > 0 else ""
    suffix = value[-visible_suffix:] if visible_suffix > 0 else ""
    return f"{prefix}...{suffix}"


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def migrate_legacy_encrypted_secrets(db: Session) -> int:
    """Convert any legacy Fernet-encrypted tokens (gAAAAA...) in SQLite to plaintext once."""
    from app.modules.facebook.models import (
        FbBmApp,
        FbBmConnection,
        FbToken,
        FbTokenPage,
    )
    from app.modules.stories.models import StoryCmsConfig

    migrated = 0
    targets = [
        (FbToken, "encrypted_token"),
        (FbTokenPage, "encrypted_page_access_token"),
        (FbBmConnection, "encrypted_token"),
        (FbBmApp, "encrypted_app_secret"),
        (StoryCmsConfig, "encrypted_api_token"),
        (StoryCmsConfig, "encrypted_upload_token"),
    ]
    for model_cls, col_name in targets:
        try:
            rows = db.execute(select(model_cls)).scalars().all()
        except Exception:
            continue
        for row in rows:
            raw = getattr(row, col_name, None)
            if isinstance(raw, str) and raw.startswith("gAAAAA"):
                plain = _try_decrypt_legacy_fernet(raw)
                if plain != raw:
                    setattr(row, col_name, plain)
                    migrated += 1

    if migrated > 0:
        db.commit()
    return migrated
