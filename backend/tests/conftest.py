import pytest

from backend.config import settings


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "temp_dir", str(tmp_path))
    monkeypatch.setattr(settings, "allow_private_urls", True)
    monkeypatch.setattr(settings, "file_cleanup_delay", 0)
    yield
