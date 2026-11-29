import re
from typing import Literal, Optional

from pydantic import BaseModel, HttpUrl, field_validator, model_validator

OutputFormat = Literal["mp4", "mp4_h264", "webm", "mp3", "wav"]
AUDIO_FORMATS = {"mp3", "wav"}

# Accepts "90", "90.5", "1:30", "01:30.25", "1:02:03", "01:02:03.5"
_TIME_RE = re.compile(r"^(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)$")


def parse_timestamp(value: str) -> float:
    """Convert a user supplied timestamp to seconds. Raises ValueError if invalid."""
    value = value.strip()
    match = _TIME_RE.match(value)
    if not match:
        raise ValueError("Use seconds or HH:MM:SS (e.g. 90, 1:30 or 00:01:30.5)")
    a, b, secs = match.groups()
    # With one colon group the value is MM:SS; with two it is HH:MM:SS.
    hours, minutes = (int(a), int(b)) if b is not None else (0, int(a) if a else 0)
    seconds = float(secs)
    if (a is not None and seconds >= 60) or (b is not None and minutes >= 60):
        raise ValueError("Minutes and seconds must be below 60")
    return hours * 3600 + minutes * 60 + seconds


class DownloadRequest(BaseModel):
    url: HttpUrl
    startTime: Optional[float] = None   # seconds (parsed from string input)
    endTime: Optional[float] = None
    isVertical: bool = False
    format: OutputFormat = "mp4"

    @field_validator("startTime", "endTime", mode="before")
    @classmethod
    def _parse_time(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if isinstance(value, (int, float)):
            seconds = float(value)
        else:
            seconds = parse_timestamp(str(value))
        if seconds < 0:
            raise ValueError("Time cannot be negative")
        return seconds

    @model_validator(mode="after")
    def _check_range(self):
        if self.startTime is not None and self.endTime is not None and self.endTime <= self.startTime:
            raise ValueError("End time must be after start time")
        if self.isVertical and self.format in AUDIO_FORMATS:
            self.isVertical = False  # meaningless for audio-only output
        return self

    @property
    def audio_only(self) -> bool:
        return self.format in AUDIO_FORMATS

    @property
    def needs_processing(self) -> bool:
        return (
            self.startTime is not None
            or self.endTime is not None
            or self.isVertical
            or self.format != "mp4"
        )


class DownloadResponse(BaseModel):
    task_id: str


class TaskStatus(BaseModel):
    status: str
    progress: float
    title: Optional[str] = None
    error: Optional[str] = None
