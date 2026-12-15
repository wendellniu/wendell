import json

from fastapi.testclient import TestClient

from app.config_store import RuntimeConfigStore
from app.main import app
from app.secrets import decrypt_secret, encrypt_secret
from app.settings import Settings


def test_safe_defaults_and_validation():
    config = Settings()
    assert config.execution_mode == "paper"
    assert config.live_trading_enabled is False
    assert config.live_auto_trading_enabled is False
    assert config.auto_trading_enabled is False
    assert config.kill_switch_enabled is False
    assert config.max_auto_notional_usd == 50
    assert config.max_auto_positions == 2


def test_config_read_update_persist_and_secret_encryption(tmp_path):
    config_path = tmp_path / "runtime-config.json"
    from app.api import get_state

    current = get_state()
    current.config_store = RuntimeConfigStore(config_path)
    current.sync_runtime_config()

    with TestClient(app) as client:
        response = client.get("/api/v1/config")
        assert response.status_code == 200
        assert response.json()["persisted"] is True

        update = client.post("/api/v1/config", json={
            "values": {
                "max_auto_notional_usd": 25,
                "auto_trading_enabled": False,
                "symbol_blacklist": ["BADUSDT"],
            }
        })
        assert update.status_code == 200
        payload = update.json()
        assert payload["max_auto_notional_usd"] == 25
        assert payload["auto_trading_enabled"] is False
        assert payload["symbol_blacklist"] == ["BADUSDT"]
        assert "plaintext-secret" not in update.text

        audit = client.get("/api/v1/config/audit")
        assert audit.status_code == 200
        assert audit.json()[0]["changed_fields"] == [
            "max_auto_notional_usd",
            "symbol_blacklist",
        ]

    persisted = json.loads(config_path.read_text())
    assert persisted["config"]["max_auto_notional_usd"] == 25
    assert persisted["audit_log"][0]["changed_by"] == "dashboard"

    restarted = RuntimeConfigStore(config_path)
    assert restarted.document["config"]["max_auto_notional_usd"] == 25


def test_invalid_config_returns_serializable_validation_errors(tmp_path):
    from app.api import get_state

    current = get_state()
    current.config_store = RuntimeConfigStore(tmp_path / "invalid-config.json")
    current.sync_runtime_config()
    with TestClient(app) as client:
        response = client.post("/api/v1/config", json={
            "values": {
                "execution_mode": "live",
                "live_trading_enabled": False,
            }
        })
        assert response.status_code == 422
        errors = response.json()["detail"]
        assert errors[0]["msg"] == "Value error, live execution requires live_trading_enabled"
        assert "input" not in errors[0]
        assert "ctx" not in errors[0]


def test_partial_save_uses_persisted_config_not_stale_memory(tmp_path):
    config_path = tmp_path / "runtime-config.json"
    store = RuntimeConfigStore(config_path)
    settings = Settings()
    store.save(settings, {"execution_mode": "paper", "auto_trading_enabled": False})

    stale_settings = Settings(auto_trading_enabled=False)
    stale_settings.live_trading_enabled = True
    stale_settings.execution_mode = "live"
    object.__setattr__(stale_settings, "live_trading_enabled", False)
    audit_entry = store.save(stale_settings, {"auto_trading_enabled": True})

    assert audit_entry["changed_fields"] == ["auto_trading_enabled"]
    persisted = json.loads(config_path.read_text())
    assert persisted["config"]["execution_mode"] == "paper"
    assert persisted["config"]["auto_trading_enabled"] is True
    assert stale_settings.execution_mode == "paper"
    assert stale_settings.auto_trading_enabled is True


def test_apply_live_config_avoids_invalid_intermediate_state(tmp_path):
    config_path = tmp_path / "runtime-config.json"
    store = RuntimeConfigStore(config_path)
    store.save(Settings(), {"execution_mode": "live", "live_trading_enabled": True})

    settings = Settings()
    store.apply(settings)

    assert settings.execution_mode == "live"
    assert settings.live_trading_enabled is True


def test_secret_roundtrip_is_not_plaintext(tmp_path, monkeypatch):
    from app import secrets

    monkeypatch.setattr(secrets, "MASTER_KEY_PATH", tmp_path / "master.key")
    encrypted = encrypt_secret("plaintext-secret")
    assert encrypted != "plaintext-secret"
    assert decrypt_secret(encrypted) == "plaintext-secret"
