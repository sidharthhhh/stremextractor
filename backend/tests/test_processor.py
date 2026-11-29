import json
import os
import shutil
import subprocess

import pytest

from backend.services.processor import build_ffmpeg_args, output_extension, process_video

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def test_args_audio_only_drops_video():
    args = build_ffmpeg_args("in.mp4", "out.mp3", fmt="mp3")
    assert "-vn" in args and "libmp3lame" in args
    assert "-filter_complex" not in args


def test_args_plain_trim_uses_stream_copy():
    args = build_ffmpeg_args("in.mp4", "out.mp4", start=1.5, end=4)
    assert args[args.index("-ss") + 1] == "1.500"
    assert args[args.index("-to") + 1] == "4.000"
    assert args.index("-ss") < args.index("-i")
    assert ["-c", "copy"] == args[args.index("-c"):args.index("-c") + 2]


def test_args_vertical_reencodes_with_optional_audio():
    args = build_ffmpeg_args("in.mp4", "out.mp4", is_vertical=True)
    assert "-filter_complex" in args and "libx264" in args
    assert "0:a:0?" in args


def test_output_extension():
    assert output_extension("webm") == ".webm"
    assert output_extension("mp4_h264") == ".mp4"
    assert output_extension("wav") == ".wav"


def _probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
         "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


@pytest.fixture(scope="module")
def sample_video(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("media") / "sample.mp4")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=6",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
         "-c:v", "libx264", "-g", "25", "-c:a", "aac", "-shortest", path],
        check=True,
    )
    return path


@pytest.fixture(scope="module")
def silent_video(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("media") / "silent.mp4")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=3",
         "-c:v", "libx264", path],
        check=True,
    )
    return path


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
@pytest.mark.parametrize("fmt", ["mp4", "mp4_h264", "webm", "mp3", "wav"])
def test_process_formats_with_trim(sample_video, tmp_path, fmt):
    out = str(tmp_path / f"out{output_extension(fmt)}")
    progress = []
    process_video(sample_video, out, start=1, end=4, fmt=fmt, duration=6, on_progress=progress.append)
    info = _probe(out)
    assert abs(float(info["format"]["duration"]) - 3) < 1.0
    types = {s["codec_type"] for s in info["streams"]}
    assert types == ({"audio"} if fmt in ("mp3", "wav") else {"video", "audio"})
    assert progress and all(0 <= p <= 1 for p in progress)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_process_vertical(sample_video, tmp_path):
    out = str(tmp_path / "vertical.mp4")
    process_video(sample_video, out, end=2, is_vertical=True)
    video = next(s for s in _probe(out)["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1080, 1920)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_process_video_without_audio(silent_video, tmp_path):
    out = str(tmp_path / "out.mp4")
    process_video(silent_video, out, is_vertical=True)
    assert os.path.getsize(out) > 0
