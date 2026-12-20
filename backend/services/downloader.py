import glob
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from typing import Callable, Optional

import yt_dlp

from backend.config import settings
from backend.services.ytdlp_options import anti_bot_options, scrub_process_manager_env

logger = logging.getLogger(__name__)

# Must happen before yt-dlp spawns its JS runtime (see ytdlp_options).
scrub_process_manager_env()

ProgressCallback = Callable[[float], None]

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_BOT_CHECK_RE = re.compile(
    r"Sign in to confirm|not a bot|LOGIN_REQUIRED|IP is likely being blocked", re.IGNORECASE
)
_PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")


class DownloadError(Exception):
    """Raised with a user-presentable message when yt-dlp fails."""


@dataclass
class DownloadResult:
    path: str
    title: Optional[str]
    duration: Optional[float]


class _YtdlpLogger:
    """Route yt-dlp output through the standard logging module."""

    def debug(self, msg):
        if not msg.startswith("[debug] "):
            logger.debug(msg)

    def info(self, msg):
        logger.debug(msg)

    def warning(self, msg):
        logger.warning(msg)

    def error(self, msg):
        logger.error(msg)


def _clean_error(exc: Exception) -> str:
    msg = _ANSI_RE.sub("", str(exc)).strip()
    msg = re.sub(r"^ERROR:\s*", "", msg)
    if _BOT_CHECK_RE.search(msg):
        logger.warning(
            "Blocked by the site's bot check: %s. Configure YTDLP_PROXY (e.g. Cloudflare WARP), "
            "YTDLP_POT_PROVIDER_URL, or YTDLP_COOKIES_FILE (see README > YouTube bot checks).", msg
        )
        return (
            "The site asked this server to sign in or prove it isn't a bot, so the video "
            "can't be downloaded right now. Please try again later."
        )
    return msg or "Download failed"


def _private_cookie_copy(output_dir: str, task_id: str) -> Optional[str]:
    """
    yt-dlp rewrites its cookie file when it finishes, so concurrent jobs must not share
    one. Give each job its own copy and leave the configured file untouched.
    """
    source = settings.ytdlp_cookies_file
    if not source:
        return None
    if not os.path.isfile(source):
        logger.error("YTDLP_COOKIES_FILE %s does not exist; continuing without cookies", source)
        return None
    os.makedirs(output_dir, exist_ok=True)
    copy = os.path.join(output_dir, f"cookies_{task_id}.txt")
    shutil.copyfile(source, copy)
    return copy


def _remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _find_output(output_dir: str, task_id: str) -> Optional[str]:
    """Locate the finished (non-partial) file yt-dlp wrote for this task."""
    candidates = [
        p for p in glob.glob(os.path.join(output_dir, f"{glob.escape(task_id)}.*"))
        if not any(s in os.path.basename(p) for s in _PARTIAL_SUFFIXES)
    ]
    if not candidates:
        return None
    return max(candidates, key=os.path.getsize)


def download_video(
    url: str,
    task_id: str,
    output_dir: str,
    *,
    audio_only: bool = False,
    max_filesize: Optional[int] = None,
    on_progress: Optional[ProgressCallback] = None,
) -> DownloadResult:
    """
    Download a single video (or just its audio track) into output_dir.

    on_progress receives the overall download fraction in [0, 1], accounting for
    separately downloaded video and audio streams.
    """
    os.makedirs(output_dir, exist_ok=True)
    finished_parts: set = set()

    def progress_hook(d):
        if on_progress is None:
            return
        info = d.get("info_dict") or {}
        n_parts = len(info.get("requested_formats") or []) or 1
        filename = d.get("filename")
        if d["status"] == "finished":
            finished_parts.add(filename)
            frac = 1.0
        elif d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            frac = (d.get("downloaded_bytes", 0) / total) if total else 0.0
        else:
            return
        done = len(finished_parts - {filename})
        on_progress(min(1.0, (done + min(frac, 1.0)) / n_parts))

    if audio_only:
        # No point fetching video we'll throw away.
        fmt = "bestaudio/best"
    else:
        # Prefer MP4-native streams (cheap remux), fall back to anything.
        fmt = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"

    ydl_opts = {
        "format": fmt,
        "outtmpl": os.path.join(output_dir, f"{task_id}.%(ext)s"),
        "noplaylist": True,
        "progress_hooks": [progress_hook],
        "quiet": True,
        "noprogress": True,
        "logger": _YtdlpLogger(),
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "overwrites": True,
    }
    cookie_file = _private_cookie_copy(output_dir, task_id)
    ydl_opts.update(anti_bot_options(cookie_file))
    if not audio_only:
        ydl_opts["merge_output_format"] = "mp4"
    if max_filesize:
        ydl_opts["max_filesize"] = max_filesize

    info = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        # Windows: antivirus/ffmpeg can briefly lock the merged temp file and make
        # yt-dlp's final rename fail even though the download itself succeeded.
        if "WinError 32" in str(exc):
            time.sleep(1)
            temp_file = os.path.join(output_dir, f"{task_id}.temp.mp4")
            if os.path.exists(temp_file):
                try:
                    os.replace(temp_file, os.path.join(output_dir, f"{task_id}.mp4"))
                except OSError:
                    pass
        path = _find_output(output_dir, task_id)
        if path is None:
            raise DownloadError(_clean_error(exc)) from exc
        logger.warning("Task %s: recovered output after yt-dlp error: %s", task_id, exc)
    finally:
        if cookie_file:
            _remove_quietly(cookie_file)

    path = None
    if info:
        for item in info.get("requested_downloads") or []:
            candidate = item.get("filepath")
            if candidate and os.path.exists(candidate):
                path = candidate
                break
    path = path or _find_output(output_dir, task_id)
    if path is None:
        raise DownloadError("Download finished but no output file was produced (file may exceed the size limit)")

    return DownloadResult(
        path=path,
        title=(info or {}).get("title"),
        duration=(info or {}).get("duration"),
    )
