"""
Thread-safe in-memory task store.

Jobs run in worker threads while the API reads status from the event loop, so all
access goes through a lock. State is intentionally process-local: run a single
backend worker process (the default) so status polling hits the same store.
"""

import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

TERMINAL_STATUSES = {"completed", "failed"}
ACTIVE_STATUSES = {"queued", "downloading", "processing"}


@dataclass
class Task:
    id: str
    status: str = "queued"
    progress: float = 0.0
    title: Optional[str] = None
    result_file: Optional[str] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class TaskStore:
    def __init__(self) -> None:
        self._tasks: Dict[str, Task] = {}
        self._lock = threading.Lock()

    def create(self, task_id: str) -> Task:
        with self._lock:
            task = Task(id=task_id)
            self._tasks[task_id] = task
            return Task(**asdict(task))

    def get(self, task_id: str) -> Optional[Task]:
        """Return a snapshot copy of the task (safe to read without the lock)."""
        with self._lock:
            task = self._tasks.get(task_id)
            return Task(**asdict(task)) if task else None

    def update(self, task_id: str, **fields) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            for key, value in fields.items():
                setattr(task, key, value)
            task.updated_at = time.time()

    def count_active(self) -> int:
        with self._lock:
            return sum(1 for t in self._tasks.values() if t.status in ACTIVE_STATUSES)

    def pop_expired(self, ttl_seconds: float) -> List[Task]:
        """Remove and return finished tasks whose last update is older than the TTL."""
        cutoff = time.time() - ttl_seconds
        with self._lock:
            expired = [
                t for t in self._tasks.values()
                if t.status in TERMINAL_STATUSES and t.updated_at < cutoff
            ]
            for t in expired:
                del self._tasks[t.id]
            return expired

    def snapshot(self) -> Dict[str, dict]:
        with self._lock:
            return {tid: asdict(t) for tid, t in self._tasks.items()}


tasks = TaskStore()
