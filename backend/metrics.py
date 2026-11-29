"""
Prometheus metrics.

Exposed on a dedicated port (METRICS_PORT) rather than the public API port, so
the ingress never publishes them. Disabled when METRICS_PORT=0 (the default
for local development).
"""

import logging
import time
from typing import Optional

from prometheus_client import Counter, Gauge, Histogram, start_http_server
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

JOBS_TOTAL = Counter(
    "streamextractor_jobs_total",
    "Finished jobs by output format and result",
    ["format", "result"],
)
JOB_DURATION = Histogram(
    "streamextractor_job_duration_seconds",
    "End-to-end job duration (download + processing)",
    ["format"],
    buckets=(1, 2.5, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800),
)
JOBS_REJECTED = Counter(
    "streamextractor_jobs_rejected_total",
    "Download requests rejected before a job was created",
    ["reason"],
)
JOBS_ACTIVE = Gauge("streamextractor_jobs_active", "Jobs queued or running")
FFMPEG_AVAILABLE = Gauge("streamextractor_ffmpeg_available", "1 if ffmpeg is on PATH")

HTTP_REQUESTS = Counter(
    "streamextractor_http_requests_total",
    "HTTP requests by route template",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "streamextractor_http_request_duration_seconds",
    "HTTP request latency by route template",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)


class MetricsMiddleware:
    """Record request count/latency per route template (not raw path, to keep cardinality low)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", None)
            if path is None:
                path = "/api/<unmatched>" if scope["path"].startswith("/api") else "<static>"
            method = scope["method"]
            HTTP_REQUESTS.labels(method, path, str(status["code"])).inc()
            HTTP_LATENCY.labels(method, path).observe(time.perf_counter() - start)


def start_metrics_server(port: int):
    """Start the metrics HTTP server in a background thread. Returns a handle or None."""
    if port <= 0:
        return None
    try:
        handle = start_http_server(port)
        logger.info("Prometheus metrics listening on :%d/metrics", port)
        return handle
    except OSError as exc:
        logger.error("Could not start metrics server on port %d: %s", port, exc)
        return None


def stop_metrics_server(handle: Optional[tuple]) -> None:
    if handle:
        server, _thread = handle
        server.shutdown()
