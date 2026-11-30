import grademate
from grademate.config import load_settings


def test_package_imports():
    assert grademate.__version__


def test_settings_defaults(monkeypatch):
    for key in ["PUBLIC_BASE_URL", "SYNC_INTERVAL_MINUTES"]:
        monkeypatch.delenv(key, raising=False)
    settings = load_settings()
    assert settings.sync_interval_minutes == 10
    assert not settings.public_base_url.endswith("/")
