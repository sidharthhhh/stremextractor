"""
FFmpeg post-processing (trim, vertical 9:16 conversion, format conversion).

ffmpeg is invoked directly via subprocess so we get real progress reporting,
timeouts, and full control over stream mapping (e.g. optional audio tracks).
"""

import logging
import shutil
import subprocess
import tempfile
import threading
from typing import Callable, List, Optional

logger = logging.getLogger(__name__)

OUTPUT_EXTENSIONS = {
    "mp4": ".mp4",
    "mp4_h264": ".mp4",
    "webm": ".webm",
    "mp3": ".mp3",
    "wav": ".wav",
}

# Blurred-background 9:16 layout. The background is blurred at quarter
# resolution and scaled back up: visually identical, but far cheaper than
# blurring full 1080x1920 frames.
VERTICAL_FILTER = (
    "[0:v]split=2[bgsrc][fgsrc];"
    "[bgsrc]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
    "boxblur=10:2,scale=1080:1920[bg];"
    "[fgsrc]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
    "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]"
)

H264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]
AAC_ARGS = ["-c:a", "aac", "-b:a", "192k"]


class ProcessingError(Exception):
    pass


def ffmpeg_path() -> Optional[str]:
    return shutil.which("ffmpeg")


def output_extension(fmt: str) -> str:
    return OUTPUT_EXTENSIONS.get(fmt, ".mp4")


def build_ffmpeg_args(
    input_path: str,
    output_path: str,
    *,
    start: Optional[float] = None,
    end: Optional[float] = None,
    is_vertical: bool = False,
    fmt: str = "mp4",
) -> List[str]:
    """Build the ffmpeg argument list (without the executable)."""
    args = ["-hide_banner", "-nostdin", "-y"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]  # input option: absolute timestamp in the source
    args += ["-i", input_path]

    if fmt in ("mp3", "wav"):
        args += ["-vn", "-map", "0:a:0"]
        if fmt == "mp3":
            args += ["-c:a", "libmp3lame", "-q:a", "2"]
        else:
            args += ["-c:a", "pcm_s16le"]
    else:
        if is_vertical:
            args += ["-filter_complex", VERTICAL_FILTER, "-map", "[v]"]
        else:
            args += ["-map", "0:v:0"]
        args += ["-map", "0:a:0?"]  # audio is optional (e.g. GIF-style posts)

        if fmt == "webm":
            args += [
                "-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0",
                "-deadline", "good", "-cpu-used", "4", "-row-mt", "1",
                "-c:a", "libopus", "-b:a", "128k",
            ]
        elif fmt == "mp4_h264" or is_vertical:
            args += H264_ARGS + AAC_ARGS
        else:
            # Plain mp4 trim: stream copy (fast, cuts on the nearest keyframe).
            args += ["-c", "copy"]

        if fmt in ("mp4", "mp4_h264"):
            args += ["-movflags", "+faststart"]

    args += ["-progress", "pipe:1", "-nostats", output_path]
    return args


def process_video(
    input_path: str,
    output_path: str,
    *,
    start: Optional[float] = None,
    end: Optional[float] = None,
    is_vertical: bool = False,
    fmt: str = "mp4",
    duration: Optional[float] = None,
    timeout: Optional[float] = None,
    on_progress: Optional[Callable[[float], None]] = None,
) -> str:
    """
    Run ffmpeg. `duration` is the source duration (seconds) and is only used to
    compute progress; on_progress receives a fraction in [0, 1].
    """
    exe = ffmpeg_path()
    if exe is None:
        raise ProcessingError("FFmpeg is not installed or not on the system PATH")

    args = [exe] + build_ffmpeg_args(
        input_path, output_path, start=start, end=end, is_vertical=is_vertical, fmt=fmt
    )

    # Expected output length, for progress reporting.
    seg_end = end if end is not None else duration
    expected = (seg_end - (start or 0.0)) if seg_end else None

    logger.debug("Running: %s", " ".join(args))
    with tempfile.TemporaryFile() as stderr_file:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            stdin=subprocess.DEVNULL,
            text=True,
        )
        timed_out = threading.Event()

        def _kill():
            timed_out.set()
            proc.kill()

        timer = threading.Timer(timeout, _kill) if timeout else None
        if timer:
            timer.daemon = True
            timer.start()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if on_progress and expected and line.startswith("out_time_us="):
                    try:
                        seconds = int(line.split("=", 1)[1]) / 1_000_000
                    except ValueError:
                        continue
                    on_progress(max(0.0, min(1.0, seconds / expected)))
            returncode = proc.wait()
        finally:
            if timer:
                timer.cancel()

        if timed_out.is_set():
            raise ProcessingError("Processing timed out")
        if returncode != 0:
            stderr_file.seek(0)
            tail = stderr_file.read().decode("utf-8", "replace").strip().splitlines()[-15:]
            logger.error("ffmpeg failed (exit %s):\n%s", returncode, "\n".join(tail))
            raise ProcessingError("FFmpeg failed to process the video")

    return output_path
