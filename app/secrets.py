from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet


MASTER_KEY_PATH = Path(os.getenv("CONFIG_MASTER_KEY_PATH", "data/config-master.key"))
CONFIG_PATH = Path(os.getenv("RUNTIME_CONFIG_PATH", "data/runtime-config.json"))


def _load_or_create_master_key(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    path.write_bytes(key)
    path.chmod(0o600)
    return key


def get_fernet() -> Fernet:
    return Fernet(_load_or_create_master_key(MASTER_KEY_PATH))


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return get_fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    return get_fernet().decrypt(value.encode()).decode()
