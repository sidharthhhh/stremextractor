import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app
from backend.services import jobs
from backend.services.downloader import DownloadError, DownloadResult
from backend.state import tasks


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, task_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/status/{task_id}").json()
        if body["status"] in ("completed", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("task did not finish")


def _fake_download(content=b"video-bytes", title="My: Video?"):
    def fake(url, task_id, output_dir, **kwargs):
        path = os.path.join(output_dir, f"{task_id}.mp4")
        with open(path, "wb") as f:
            f.write(content)
        if kwargs.get("on_progress"):
            kwargs["on_progress"](0.5)
            kwargs["on_progress"](1.0)
        return DownloadResult(path=path, title=title, duration=10)
    return fake


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert "ffmpeg" in body


def test_download_flow_and_cleanup(client, monkeypatch):
    monkeypatch.setattr(jobs, "download_video", _fake_download())
    resp = client.post("/api/download", json={"url": "https://example.com/v"})
    assert resp.status_code == 202
    task_id = resp.json()["task_id"]

    status = _wait(client, task_id)
    assert status["status"] == "completed"
    assert status["progress"] == 100
    assert status["title"] == "My: Video?"

    file_resp = client.get(f"/api/file/{task_id}")
    assert file_resp.status_code == 200
    assert file_resp.content == b"video-bytes"
    assert file_resp.headers["content-type"] == "video/mp4"
    assert "My%20Video.mp4" in file_resp.headers["content-disposition"]

    # cleanup delay is 0 in tests; background task has run by now
    assert not os.listdir(settings.temp_dir)
    assert client.get(f"/api/file/{task_id}").status_code == 410


def test_download_failure_reports_error(client, monkeypatch):
    def boom(*args, **kwargs):
        raise DownloadError("Unsupported URL: https://example.com/v")

    monkeypatch.setattr(jobs, "download_video", boom)
    task_id = client.post("/api/download", json={"url": "https://example.com/v"}).json()["task_id"]
    status = _wait(client, task_id)
    assert status["status"] == "failed"
    assert "Unsupported URL" in status["error"]


def test_processing_pipeline_called(client, monkeypatch):
    monkeypatch.setattr(jobs, "download_video", _fake_download())
    calls = {}

    def fake_process(input_path, output_path, **kwargs):
        calls.update(kwargs, input=input_path)
        with open(output_path, "wb") as f:
            f.write(b"audio")
        return output_path

    monkeypatch.setattr(jobs, "process_video", fake_process)
    task_id = client.post(
        "/api/download",
        json={"url": "https://example.com/v", "format": "mp3", "startTime": "0:05"},
    ).json()["task_id"]
    assert _wait(client, task_id)["status"] == "completed"
    assert calls["fmt"] == "mp3" and calls["start"] == 5.0
    # original download is removed once processed output exists
    assert not os.path.exists(calls["input"])
    assert client.get(f"/api/file/{task_id}").content == b"audio"


def test_validation_errors(client):
    assert client.post("/api/download", json={"url": "not a url"}).status_code == 422
    assert client.post("/api/download", json={"url": "https://e.com", "format": "avi"}).status_code == 422
    assert client.post(
        "/api/download", json={"url": "https://e.com", "startTime": "10", "endTime": "2"}
    ).status_code == 422


def test_private_urls_blocked(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_private_urls", False)
    resp = client.post("/api/download", json={"url": "http://127.0.0.1:8000/secret"})
    assert resp.status_code == 400


def test_unknown_and_malformed_task_ids(client):
    assert client.get(f"/api/status/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/status/../../etc").status_code in (404, 422)
    assert client.get("/api/status/not-a-uuid").status_code == 422


def test_queue_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "max_queued_jobs", 0)
    resp = client.post("/api/download", json={"url": "https://example.com/v"})
    assert resp.status_code == 429


def test_expired_tasks_swept(tmp_path):
    tasks.create("old-task")
    tasks.update("old-task", status="completed")
    open(os.path.join(settings.temp_dir, "old-task.mp4"), "wb").close()
    expired = tasks.pop_expired(ttl_seconds=-1)
    assert "old-task" in [t.id for t in expired]
    assert tasks.get("old-task") is None


def test_metrics_recorded(client, monkeypatch):
    from prometheus_client import REGISTRY, generate_latest

    monkeypatch.setattr(jobs, "download_video", _fake_download())
    before = REGISTRY.get_sample_value(
        "streamextractor_jobs_total", {"format": "mp4", "result": "completed"}
    ) or 0
    task_id = client.post("/api/download", json={"url": "https://example.com/v"}).json()["task_id"]
    _wait(client, task_id)
    # the counter is incremented in the worker's finally-block, right after the status update
    deadline = time.time() + 2
    while time.time() < deadline and (REGISTRY.get_sample_value(
        "streamextractor_jobs_total", {"format": "mp4", "result": "completed"}) or 0) == before:
        time.sleep(0.02)
    assert REGISTRY.get_sample_value(
        "streamextractor_jobs_total", {"format": "mp4", "result": "completed"}
    ) == before + 1
    text = generate_latest().decode()
    assert 'route="/api/status/{task_id}"' in text  # route templates, not raw ids
    assert task_id not in text
