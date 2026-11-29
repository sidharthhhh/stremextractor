import asyncio
import glob
import logging
import os

logger = logging.getLogger(__name__)


def remove_file(filepath: str) -> None:
    try:
        os.remove(filepath)
        logger.debug("Deleted temp file: %s", filepath)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning("Failed to delete %s: %s", filepath, e)


def remove_task_files(temp_dir: str, task_id: str) -> None:
    """Delete every file belonging to a task (originals, partials, processed output)."""
    for path in glob.glob(os.path.join(temp_dir, f"{glob.escape(task_id)}*")):
        if os.path.isfile(path):
            remove_file(path)


def clear_directory(temp_dir: str) -> int:
    """Remove leftover files (e.g. from a previous crashed run). Returns count."""
    removed = 0
    for name in os.listdir(temp_dir):
        path = os.path.join(temp_dir, name)
        if os.path.isfile(path):
            remove_file(path)
            removed += 1
    return removed


async def delete_file_after_delay(filepath: str, delay_seconds: int = 5) -> None:
    await asyncio.sleep(delay_seconds)
    remove_file(filepath)
