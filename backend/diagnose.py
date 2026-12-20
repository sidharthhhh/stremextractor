"""
Check that yt-dlp can reach a video from this machine, without starting the server.

    python -m backend.diagnose "https://www.youtube.com/watch?v=jNQXAC9IVRw"

It uses exactly the same settings as the app (backend/.env + environment), prints
which JS runtime / cookies / proxy / PO-token provider are in effect, then
resolves the video's formats (no download). Run it on the server before
restarting the production process.
"""

import json
import logging
import sys

import yt_dlp

from backend.config import settings
from backend.services import ytdlp_options
from backend.services.downloader import _clean_error, _private_cookie_copy, _remove_quietly


class _WarningCollector:
    """yt-dlp logger that prints warnings/errors and remembers challenge-solving problems."""

    def __init__(self):
        self.challenge_problems = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        print(f"yt-dlp warning: {msg}")
        if "challenge" in msg.lower() or "js runtime" in msg.lower():
            self.challenge_problems.append(msg)

    def error(self, msg):
        print(f"yt-dlp error: {msg}")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip())
        return 2
    url = sys.argv[1]
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ytdlp_options.scrub_process_manager_env()

    print("Effective yt-dlp setup:")
    print(json.dumps(ytdlp_options.describe(include_paths=True), indent=2))

    cookie_file = _private_cookie_copy(settings.temp_dir, "diagnose")
    collector = _WarningCollector()
    opts = {"quiet": True, "noplaylist": True, "skip_download": True, "logger": collector}
    opts.update(ytdlp_options.anti_bot_options(cookie_file))
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        print(f"\nFAILED: {_clean_error(exc)}")
        print(f"Raw error: {exc}")
        if "bot" in str(exc).lower() or "sign in" in str(exc).lower() or "blocked" in str(exc).lower():
            print(
                "\nTo avoid sign-in on EC2/datacenter IPs, configure YTDLP_PROXY (e.g. Cloudflare WARP "
                "socks5://127.0.0.1:40000) and/or YTDLP_POT_PROVIDER_URL (see README > YouTube bot checks)."
            )
        return 1
    finally:
        if cookie_file:
            _remove_quietly(cookie_file)

    formats = info.get("formats") or []
    video = [f for f in formats if f.get("vcodec") not in (None, "none")]
    best = max((f.get("height") or 0 for f in video), default=0)
    print(f"\nOK: {info.get('title')!r} - {len(formats)} formats, best video {best}p")
    if collector.challenge_problems:
        print("JS challenge solving reported problems (see warnings above); some formats may be missing.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
