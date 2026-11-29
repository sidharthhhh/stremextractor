"""
Download + process pipeline, executed on a bounded worker pool.

Progress model (single 0-100 bar across stages):
  - download only:            download 0 -> 99, then completed = 100
  - download + processing:    download 0 -> 70, processing 70 -> 99
"""

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from backend import metrics
from backend.config import settings
from backend.models import DownloadRequest
from backend.services.downloader import DownloadError, download_video
from backend.services.processor import ProcessingError, output_extension, process_video
from backend.state import tasks
from backend.utils.cleanup import remove_file, remove_task_files

logger = logging.getLogger(__name__)

_executor: Optional[ThreadPoolExecutor] = None


def start_executor() -> None:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=max(1, settings.max_concurrent_jobs), thread_name_prefix="job"
        )


def shutdown_executor() -> None:
    global _executor
    if _executor is not None:
        _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None


def submit(request: DownloadRequest, task_id: str) -> None:
    start_executor()
    assert _executor is not None
    _executor.submit(run_job, request, task_id)


def _progress_reporter(task_id: str, status: str, lo: float, hi: float):
    last = {"value": -1.0}

    def report(fraction: float) -> None:
        value = round(lo + (hi - lo) * fraction, 1)
        if value != last["value"]:  # avoid lock churn on chatty hooks
            last["value"] = value
            tasks.update(task_id, status=status, progress=value)

    return report


def run_job(request: DownloadRequest, task_id: str) -> None:
    temp_dir = settings.temp_dir
    needs_processing = request.needs_processing
    download_ceiling = 70.0 if needs_processing else 99.0
    started = time.monotonic()
    result_label = "failed"

    try:
        tasks.update(task_id, status="downloading", progress=0.0)
        result = download_video(
            str(request.url),
            task_id,
            temp_dir,
            audio_only=request.audio_only,
            max_filesize=settings.max_filesize_bytes,
            on_progress=_progress_reporter(task_id, "downloading", 0.0, download_ceiling),
        )
        tasks.update(task_id, title=result.title)
        final_path = result.path

        if needs_processing:
            tasks.update(task_id, status="processing", progress=download_ceiling)
            processed = os.path.join(temp_dir, f"{task_id}_processed{output_extension(request.format)}")
            process_video(
                result.path,
                processed,
                start=request.startTime,
                end=request.endTime,
                is_vertical=request.isVertical,
                fmt=request.format,
                duration=result.duration,
                timeout=settings.ffmpeg_timeout_seconds,
                on_progress=_progress_reporter(task_id, "processing", download_ceiling, 99.0),
            )
            remove_file(result.path)
            final_path = processed

        tasks.update(task_id, status="completed", progress=100.0, result_file=final_path)
        result_label = "completed"
        logger.info("Task %s completed: %s", task_id, os.path.basename(final_path))

    except (DownloadError, ProcessingError) as exc:
        logger.warning("Task %s failed: %s", task_id, exc)
        tasks.update(task_id, status="failed", error=str(exc))
        remove_task_files(temp_dir, task_id)
    except Exception:
        logger.exception("Task %s crashed", task_id)
        tasks.update(task_id, status="failed", error="Unexpected server error")
        remove_task_files(temp_dir, task_id)
    finally:
        metrics.JOBS_TOTAL.labels(request.format, result_label).inc()
        metrics.JOB_DURATION.labels(request.format).observe(time.monotonic() - started)
