from functools import lru_cache
import hashlib
import keyring
from keyring.errors import KeyringError
from cryptography.fernet import Fernet

from app.core.config import get_settings

KEYRING_SERVICE = "anhtonton-studio"
KEYRING_USERNAME = "master-fernet-key"


def _load_or_create_master_key() -> bytes:
    settings = get_settings()
    if settings.encryption_key:
        return settings.encryption_key.encode("utf-8")

    try:
        existing = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        if existing:
            return existing.encode("utf-8")
        generated = Fernet.generate_key().decode("utf-8")
        keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, generated)
        return generated.encode("utf-8")
    except KeyringError:
        # Fallback for CI/headless environments without OS credential store
        return Fernet.generate_key()


@lru_cache
def _get_fernet() -> Fernet:
    return Fernet(_load_or_create_master_key())


def encrypt_secret(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def mask_secret(value: str, visible_prefix: int = 4, visible_suffix: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= visible_prefix + visible_suffix:
        return "*" * len(value)
    return f"{value[:visible_prefix]}...{value[-visible_suffix:]}"


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()
