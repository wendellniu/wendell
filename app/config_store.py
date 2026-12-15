from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .secrets import CONFIG_PATH, get_fernet
from .settings import Settings


class RuntimeConfigStore:
    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self.document: dict[str, Any] = {"config": {}, "secrets": {}, "audit_log": []}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text())
            if not isinstance(loaded, dict):
                return
            self.document = {
                "config": loaded.get("config", {}),
                "secrets": loaded.get("secrets", {}),
                "audit_log": loaded.get("audit_log", []),
            }
        except (OSError, json.JSONDecodeError):
            return

    def reload(self) -> None:
        self.load()

    def apply(self, settings: Settings) -> None:
        values = self.document.get("config", {})
        if not values:
            return
        validated = Settings(**values)
        for field_name in Settings.model_fields:
            object.__setattr__(settings, field_name, getattr(validated, field_name))

    def secret(self, name: str) -> str:
        encrypted = self.document.get("secrets", {}).get(name, "")
        if not encrypted:
            return ""
        try:
            return get_fernet().decrypt(encrypted.encode()).decode()
        except (ValueError, OSError):
            return ""

    def has_secret(self, name: str) -> bool:
        return bool(self.document.get("secrets", {}).get(name))

    def set_secret(self, name: str, plaintext: str) -> None:
        if plaintext:
            self.document.setdefault("secrets", {})[name] = get_fernet().encrypt(plaintext.encode()).decode()
        else:
            self.document.setdefault("secrets", {}).pop(name, None)

    def save(
        self,
        settings: Settings,
        values: dict[str, Any],
        changed_by: str = "dashboard",
    ) -> dict[str, Any]:
        persisted_values = dict(self.document.get("config", {}))
        persisted = Settings(**persisted_values)
        current = persisted.model_dump()
        current.update(values)
        validated = Settings(**current)
        changed = {
            field_name: value
            for field_name, value in values.items()
            if field_name in Settings.model_fields and current.get(field_name) != getattr(persisted, field_name)
        }
        for field_name in Settings.model_fields:
            object.__setattr__(settings, field_name, getattr(validated, field_name))
        self.document["config"] = {
            field_name: getattr(validated, field_name)
            for field_name in Settings.model_fields
            if not field_name.endswith("_status") and not field_name.endswith("_updated_at")
        }
        audit_entry = {
            "id": f"cfg-{int(time.time() * 1000)}",
            "changed_by": changed_by,
            "changed_fields": sorted(changed),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        self.document.setdefault("audit_log", []).insert(0, audit_entry)
        del self.document["audit_log"][200:]
        self._write_atomic()
        return audit_entry

    def audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.document.get("audit_log", [])[:limit]

    def _write_atomic(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix="runtime-config-", suffix=".json", dir=self.path.parent)
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w") as handle:
                json.dump(self.document, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            temporary_path.chmod(0o600)
            os.replace(temporary_path, self.path)
        finally:
            temporary_path.unlink(missing_ok=True)


def fernet_available() -> bool:
    try:
        get_fernet()
        return True
    except (ValueError, OSError):
        return False
