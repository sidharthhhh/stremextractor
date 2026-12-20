import asyncio
import logging
import mimetypes
import os
import re
import uuid
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend import metrics
from backend.config import settings
from backend.models import DownloadRequest, DownloadResponse, TaskStatus
from backend.services import jobs
from backend.services.processor import ffmpeg_path
from backend.services import ytdlp_options
from backend.state import tasks
from backend.utils.cleanup import clear_directory, delete_file_after_delay, remove_task_files
from backend.utils.url_guard import UnsafeURLError, ensure_public_url

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
logger = logging.getLogger("backend")


async def _sweeper() -> None:
    """Periodically drop finished tasks (and their files) that nobody collected."""
    while True:
        await asyncio.sleep(settings.cleanup_interval_seconds)
        try:
            for task in tasks.pop_expired(settings.task_ttl_seconds):
                remove_task_files(settings.temp_dir, task.id)
        except Exception:
            logger.exception("Cleanup sweep failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    os.makedirs(settings.temp_dir, exist_ok=True)
    removed = clear_directory(settings.temp_dir)
    if removed:
        logger.info("Removed %d leftover file(s) from %s", removed, settings.temp_dir)
    if ffmpeg_path() is None:
        logger.warning("FFmpeg not found on PATH: trimming/conversion and stream merging will fail")
    metrics.FFMPEG_AVAILABLE.set(1 if ffmpeg_path() else 0)
    metrics.JOBS_ACTIVE.set_function(tasks.count_active)
    metrics_server = metrics.start_metrics_server(settings.metrics_port)
    jobs.start_executor()
    sweeper = asyncio.create_task(_sweeper())
    try:
        yield
    finally:
        sweeper.cancel()
        jobs.shutdown_executor()
        metrics.stop_metrics_server(metrics_server)


app = FastAPI(
    title="StreamExtractor API",
    lifespan=lifespan,
    docs_url="/api/docs" if settings.debug else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.debug else None,
)

app.add_middleware(metrics.MetricsMiddleware)

if settings.cors_origins_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )


def _safe_filename(title: str | None, task_id: str, ext: str) -> str:
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", title or "").strip().strip(".")
    base = re.sub(r"\s+", " ", base)[:120] or f"video_{task_id[:8]}"
    return f"{base}{ext}"


def _get_task_or_404(task_id: uuid.UUID):
    task = tasks.get(str(task_id))
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found or expired")
    return task


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "ffmpeg": ffmpeg_path() is not None,
        "active_jobs": tasks.count_active(),
        "ytdlp": ytdlp_options.describe(),
    }


@app.post("/api/download", response_model=DownloadResponse, status_code=202)
async def api_download(request: DownloadRequest):
    if not settings.allow_private_urls:
        try:
            await run_in_threadpool(ensure_public_url, str(request.url))
        except UnsafeURLError as exc:
            metrics.JOBS_REJECTED.labels("unsafe_url").inc()
            raise HTTPException(status_code=400, detail=str(exc))

    if tasks.count_active() >= settings.max_queued_jobs:
        metrics.JOBS_REJECTED.labels("queue_full").inc()
        raise HTTPException(status_code=429, detail="Server is busy, please try again shortly")

    task_id = str(uuid.uuid4())
    tasks.create(task_id)
    jobs.submit(request, task_id)
    logger.info("Task %s queued (%s, format=%s)", task_id, request.url.host, request.format)
    return DownloadResponse(task_id=task_id)


@app.get("/api/status/{task_id}", response_model=TaskStatus)
async def api_status(task_id: uuid.UUID):
    task = _get_task_or_404(task_id)
    return TaskStatus(status=task.status, progress=task.progress, title=task.title, error=task.error)


@app.get("/api/file/{task_id}")
async def api_get_file(task_id: uuid.UUID, background_tasks: BackgroundTasks):
    task = _get_task_or_404(task_id)
    if task.status != "completed" or not task.result_file:
        raise HTTPException(status_code=409, detail="File is not ready yet")

    filepath = task.result_file
    if not os.path.exists(filepath):
        raise HTTPException(status_code=410, detail="File has already been downloaded or expired")

    ext = os.path.splitext(filepath)[1]
    media_type = mimetypes.guess_type(filepath)[0] or "application/octet-stream"

    # Runs after the response body has been fully sent.
    background_tasks.add_task(delete_file_after_delay, filepath, settings.file_cleanup_delay)
    return FileResponse(
        path=filepath,
        filename=_safe_filename(task.title, task.id, ext),
        media_type=media_type,
    )


if settings.debug:
    @app.get("/api/debug/tasks")
    async def debug_tasks():
        return tasks.snapshot()


# Serve the built frontend from the same origin (used by the Docker image).
if settings.static_dir and os.path.isdir(settings.static_dir):
    app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=settings.host, port=settings.port, reload=settings.reload)
