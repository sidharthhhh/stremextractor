import pytest
from pydantic import ValidationError

from backend.models import DownloadRequest, parse_timestamp

URL = "https://example.com/video"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("90", 90.0),
        ("1.5", 1.5),
        ("1:30", 90.0),
        ("01:30.25", 90.25),
        ("1:02:03", 3723.0),
        ("00:00:05.5", 5.5),
        (" 10 ", 10.0),
    ],
)
def test_parse_timestamp(value, expected):
    assert parse_timestamp(value) == expected


@pytest.mark.parametrize("value", ["abc", "1:2:3:4", "00:61", "1:60:00", "-5", "1,5"])
def test_parse_timestamp_rejects(value):
    with pytest.raises(ValueError):
        parse_timestamp(value)


def test_request_defaults():
    req = DownloadRequest(url=URL)
    assert req.format == "mp4"
    assert not req.needs_processing
    assert not req.audio_only


def test_request_empty_times_are_none():
    req = DownloadRequest(url=URL, startTime="", endTime="  ")
    assert req.startTime is None and req.endTime is None


def test_request_trim_parsed():
    req = DownloadRequest(url=URL, startTime="00:00:05", endTime="1:00")
    assert (req.startTime, req.endTime) == (5.0, 60.0)
    assert req.needs_processing


def test_request_end_before_start():
    with pytest.raises(ValidationError):
        DownloadRequest(url=URL, startTime="10", endTime="5")


def test_request_invalid_format():
    with pytest.raises(ValidationError):
        DownloadRequest(url=URL, format="avi")


def test_vertical_ignored_for_audio():
    req = DownloadRequest(url=URL, format="mp3", isVertical=True)
    assert req.audio_only and not req.isVertical
