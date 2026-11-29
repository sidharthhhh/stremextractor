import os
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables (or a backend/.env file).
    Every value has a sensible local-dev default so the app runs out of the box,
    while production deployments override them via real environment variables.
    """

    model_config = SettingsConfigDict(
        env_file=os.path.join(_BACKEND_DIR, ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Server ---
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False          # enable auto-reload only in local dev
    debug: bool = False           # gates the /api/debug/* endpoints
    log_level: str = "INFO"
    metrics_port: int = 0         # Prometheus /metrics on a separate port; 0 disables

    # --- CORS (comma-separated list of allowed origins; empty = same-origin only) ---
    # e.g. "https://app.example.com,https://www.example.com"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- Static frontend (optional) ---
    # If set to a directory containing the built frontend (frontend/dist), the
    # backend serves it at "/" so the whole app runs from a single origin.
    static_dir: Optional[str] = None

    # --- Storage ---
    temp_dir: str = os.path.join(_BACKEND_DIR, "temp")

    # --- Jobs ---
    max_concurrent_jobs: int = 2          # downloads/encodes running at once
    max_queued_jobs: int = 20             # pending + running before returning 429
    max_filesize_mb: int = 2048           # 0 disables the limit
    ffmpeg_timeout_seconds: int = 1800    # hard cap for a single ffmpeg run

    # --- Security ---
    # Reject URLs that resolve to private/loopback/link-local addresses (SSRF guard).
    allow_private_urls: bool = False

    # --- Cleanup ---
    file_cleanup_delay: int = 60          # seconds to keep a file after it was served (allows a retry)
    task_ttl_seconds: int = 3600          # drop task + files this long after last update
    cleanup_interval_seconds: int = 60    # how often the sweeper runs

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse the comma-separated CORS origins string into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def max_filesize_bytes(self) -> Optional[int]:
        return self.max_filesize_mb * 1024 * 1024 if self.max_filesize_mb > 0 else None


# Single shared settings instance imported across the backend.
settings = Settings()
