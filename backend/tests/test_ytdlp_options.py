import os

import pytest

from backend.config import settings
from backend.services import downloader, ytdlp_options


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    for field in (
        "ytdlp_player_clients",
        "ytdlp_cookies_file",
        "ytdlp_proxy",
        "ytdlp_pot_provider_url",
        "ytdlp_source_address",
    ):
        monkeypatch.setattr(settings, field, "" if field == "ytdlp_player_clients" else None)
    monkeypatch.setattr(settings, "ytdlp_js_runtimes", "auto")
    ytdlp_options.js_runtimes.cache_clear()
    yield
    ytdlp_options.js_runtimes.cache_clear()


def test_scrubs_pm2_ipc_vars_but_keeps_node_options(monkeypatch):
    monkeypatch.setenv("NODE_CHANNEL_FD", "3")
    monkeypatch.setenv("NODE_CHANNEL_SERIALIZATION_MODE", "json")
    monkeypatch.setenv("NODE_UNIQUE_ID", "1")
    monkeypatch.setenv("NODE_OPTIONS", "--max-old-space-size=512")
    removed = ytdlp_options.scrub_process_manager_env()
    assert set(removed) == {"NODE_CHANNEL_FD", "NODE_CHANNEL_SERIALIZATION_MODE", "NODE_UNIQUE_ID"}
    assert "NODE_CHANNEL_FD" not in os.environ
    assert os.environ["NODE_OPTIONS"] == "--max-old-space-size=512"


def test_explicit_runtime_spec(monkeypatch):
    monkeypatch.setattr(settings, "ytdlp_js_runtimes", "node:/usr/bin/node, deno, bogus")
    assert ytdlp_options.js_runtimes() == {"node": {"path": "/usr/bin/node"}, "deno": {}}


def test_auto_prefers_bundled_deno(monkeypatch):
    monkeypatch.setattr(ytdlp_options, "_bundled_deno", lambda: "/venv/bin/deno")
    monkeypatch.setattr(ytdlp_options.shutil, "which", lambda exe: "/usr/bin/node" if exe == "node" else None)
    runtimes = ytdlp_options.js_runtimes()
    assert list(runtimes) == ["deno", "node"]
    assert runtimes["deno"]["path"] == "/venv/bin/deno"


def test_defaults_do_not_pin_player_clients_and_disable_unused_pot():
    opts = ytdlp_options.anti_bot_options()
    assert "player_client" not in opts["extractor_args"]["youtube"]
    assert opts["extractor_args"]["youtube"]["fetch_pot"] == ["never"]
    assert "proxy" not in opts and "cookiefile" not in opts and "source_address" not in opts


def test_pot_provider_activates_mweb_fallback_when_clients_unpinned(monkeypatch):
    monkeypatch.setattr(settings, "ytdlp_pot_provider_url", "http://127.0.0.1:4416/")
    opts = ytdlp_options.anti_bot_options()
    assert opts["extractor_args"]["youtube"]["player_client"] == ["default", "mweb"]
    assert "fetch_pot" not in opts["extractor_args"]["youtube"]
    assert opts["extractor_args"]["youtubepot-bgutilhttp"]["base_url"] == ["http://127.0.0.1:4416"]


def test_optional_settings_are_applied(monkeypatch):
    monkeypatch.setattr(settings, "ytdlp_player_clients", "tv, web_safari")
    monkeypatch.setattr(settings, "ytdlp_proxy", "socks5://127.0.0.1:40000")
    monkeypatch.setattr(settings, "ytdlp_pot_provider_url", "http://127.0.0.1:4416/")
    monkeypatch.setattr(settings, "ytdlp_source_address", "0.0.0.0")
    opts = ytdlp_options.anti_bot_options(cookie_file="/tmp/c.txt")
    assert opts["extractor_args"]["youtube"]["player_client"] == ["tv", "web_safari"]
    assert opts["extractor_args"]["youtubepot-bgutilhttp"]["base_url"] == ["http://127.0.0.1:4416"]
    assert opts["proxy"] == "socks5://127.0.0.1:40000"
    assert opts["source_address"] == "0.0.0.0"
    assert opts["cookiefile"] == "/tmp/c.txt"


def test_bot_check_error_is_friendly():
    for raw in (
        "ERROR: [youtube] abc: Sign in to confirm you're not a bot. Use --cookies-from-browser",
        "ERROR: All player responses are invalid. Your IP is likely being blocked by Youtube",
    ):
        msg = downloader._clean_error(Exception(raw))
        assert "prove it isn't a bot" in msg
        assert "--cookies" not in msg


def test_other_errors_pass_through():
    assert downloader._clean_error(Exception("ERROR: Unsupported URL: x")) == "Unsupported URL: x"
    assert downloader._clean_error(Exception("ERROR: HTTP Error 403: Forbidden")) == "HTTP Error 403: Forbidden"


def test_cookie_copy_is_private_and_removed(tmp_path, monkeypatch):
    source = tmp_path / "cookies.txt"
    source.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(settings, "ytdlp_cookies_file", str(source))
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen["cookiefile"] = opts.get("cookiefile")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            raise Exception("ERROR: [youtube] x: Sign in to confirm you're not a bot")

    monkeypatch.setattr(downloader.yt_dlp, "YoutubeDL", FakeYDL)
    with pytest.raises(downloader.DownloadError):
        downloader.download_video("https://youtu.be/x", "task1", str(tmp_path / "out"))
    assert seen["cookiefile"] and seen["cookiefile"] != str(source)
    assert not os.path.exists(seen["cookiefile"])  # removed even on failure
    assert source.exists()  # the configured file is never touched


def test_missing_cookie_file_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ytdlp_cookies_file", str(tmp_path / "missing.txt"))
    assert downloader._private_cookie_copy(str(tmp_path), "t") is None
