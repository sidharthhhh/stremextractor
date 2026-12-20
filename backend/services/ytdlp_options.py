"""
yt-dlp settings that keep YouTube downloads working on servers.

YouTube increasingly answers datacenter IPs with "Sign in to confirm you're not
a bot" (LOGIN_REQUIRED / HTTP 403). What helps, roughly in order of impact:

  1. A JavaScript runtime plus the yt-dlp-ejs solver scripts, so YouTube's
     signature/n challenges can be solved (``yt-dlp[default,deno]`` provides both).
  2. Letting yt-dlp choose its player clients instead of pinning old ones.
  3. Cookies from a real browser session (YTDLP_COOKIES_FILE).
  4. A cleaner egress IP: Cloudflare WARP or a residential proxy (YTDLP_PROXY).
  5. PO tokens from a bgutil provider (YTDLP_POT_PROVIDER_URL).

1-2 are automatic. 3-5 are opt-in through environment variables.
"""

import logging
import os
import shutil
from functools import lru_cache
from typing import Dict, List, Optional

from backend.config import settings

logger = logging.getLogger(__name__)

# PM2 (and other Node-based process managers) start the backend with an IPC
# channel and export these variables. yt-dlp launches its JS runtime without a
# custom environment, so a Node subprocess would inherit them and try to attach to
# a channel that doesn't exist, which can hang or crash it. They are only
# meaningful to the PM2-managed parent, so dropping them here is safe.
# NODE_OPTIONS is deliberately left alone: it may carry legitimate settings.
_PM2_IPC_VARS = ("NODE_CHANNEL_FD", "NODE_CHANNEL_SERIALIZATION_MODE", "NODE_UNIQUE_ID")


def scrub_process_manager_env() -> List[str]:
    removed = [key for key in _PM2_IPC_VARS if os.environ.pop(key, None) is not None]
    if removed:
        logger.info("Removed inherited process-manager variables: %s", ", ".join(removed))
    return removed


_SUPPORTED_RUNTIMES = ("deno", "node", "bun", "quickjs")
_RUNTIME_EXECUTABLES = {"deno": "deno", "node": "node", "bun": "bun", "quickjs": "qjs"}


def _bundled_deno() -> Optional[str]:
    """Path of the Deno binary installed by `pip install yt-dlp[deno]`, if any."""
    try:
        import deno  # type: ignore[import-not-found]

        path = deno.find_deno_bin()
        return path if path and os.path.exists(path) else None
    except Exception:
        return None


def _parse_runtime_spec(spec: str) -> Dict[str, dict]:
    runtimes: Dict[str, dict] = {}
    for item in filter(None, (part.strip() for part in spec.split(","))):
        name, _, path = item.partition(":")
        name = name.strip().lower()
        if name not in _SUPPORTED_RUNTIMES:
            logger.warning("Ignoring unknown JS runtime %r (supported: %s)", name, ", ".join(_SUPPORTED_RUNTIMES))
            continue
        runtimes[name] = {"path": path.strip()} if path.strip() else {}
    return runtimes


@lru_cache(maxsize=1)
def js_runtimes() -> Dict[str, dict]:
    """The `js_runtimes` option for yt-dlp (resolved once per process)."""
    spec = (settings.ytdlp_js_runtimes or "auto").strip()
    if spec.lower() != "auto":
        return _parse_runtime_spec(spec)

    runtimes: Dict[str, dict] = {}
    deno_path = _bundled_deno() or shutil.which("deno")
    if deno_path:
        runtimes["deno"] = {"path": deno_path}
    for name in ("node", "bun"):
        exe = shutil.which(_RUNTIME_EXECUTABLES[name])
        if exe:
            runtimes[name] = {"path": exe}
    if not runtimes:
        logger.warning(
            "No JavaScript runtime found: YouTube downloads will be limited or fail. "
            "Install yt-dlp[default,deno] or set YTDLP_JS_RUNTIMES."
        )
    return runtimes


def _has_ejs_scripts() -> bool:
    try:
        import yt_dlp_ejs  # type: ignore[import-not-found]  # noqa: F401

        return True
    except ImportError:
        return False


def _split(value: str) -> List[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _resolved_player_clients() -> List[str]:
    if settings.ytdlp_player_clients.strip():
        return _split(settings.ytdlp_player_clients)
    # yt-dlp's default clients (tv_samsung, visionos) do not request GVS PO tokens;
    # include mweb when a PO-token provider is configured so it is actually used.
    if settings.ytdlp_pot_provider_url and settings.ytdlp_pot_provider_url.strip():
        return ["default", "mweb"]
    return []


def anti_bot_options(cookie_file: Optional[str] = None) -> dict:
    """yt-dlp options related to YouTube's bot protection."""
    opts: dict = {"js_runtimes": js_runtimes()}

    if not _has_ejs_scripts():
        # Fetch the solver scripts at runtime rather than run without them.
        opts["remote_components"] = ["ejs:github"]

    youtube_args: Dict[str, List[str]] = {}
    clients = _resolved_player_clients()
    if clients:
        youtube_args["player_client"] = clients

    pot_url = (settings.ytdlp_pot_provider_url or "").strip().rstrip("/")
    extractor_args: Dict[str, Dict[str, List[str]]] = {}
    if pot_url:
        extractor_args["youtubepot-bgutilhttp"] = {"base_url": [pot_url]}
    else:
        # Prevent the installed bgutil plugin from probing 127.0.0.1:4416 when disabled.
        youtube_args["fetch_pot"] = ["never"]

    if youtube_args:
        extractor_args["youtube"] = youtube_args
    if extractor_args:
        opts["extractor_args"] = extractor_args

    if settings.ytdlp_proxy and settings.ytdlp_proxy.strip():
        opts["proxy"] = settings.ytdlp_proxy.strip()
    if settings.ytdlp_source_address and settings.ytdlp_source_address.strip():
        opts["source_address"] = settings.ytdlp_source_address.strip()
    if cookie_file:
        opts["cookiefile"] = cookie_file
    return opts


def describe(include_paths: bool = False) -> dict:
    """Summary for the health endpoint and the diagnose command (never includes secrets)."""
    import yt_dlp

    runtimes = js_runtimes()
    return {
        "yt_dlp": yt_dlp.version.__version__,
        "js_runtimes": (
            {name: cfg.get("path", "") for name, cfg in runtimes.items()} if include_paths else list(runtimes)
        ),
        "ejs_scripts": _has_ejs_scripts(),
        "player_clients": _resolved_player_clients() or "yt-dlp default",
        "cookies": bool(settings.ytdlp_cookies_file),
        "proxy": bool(settings.ytdlp_proxy and settings.ytdlp_proxy.strip()),
        "pot_provider": bool(settings.ytdlp_pot_provider_url and settings.ytdlp_pot_provider_url.strip()),
        "source_address": bool(settings.ytdlp_source_address and settings.ytdlp_source_address.strip()),
    }
