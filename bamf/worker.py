"""Background worker: imports queued jobs one at a time.

Runs as its own systemd service, so imports keep going when the browser tab
is closed. Run by hand with:  python -m bamf.worker
"""

import logging
import signal
import time
from pathlib import Path

from . import config, jobs
from .importer import ImportFailed, import_zip

POLL_SECONDS = 2
log = logging.getLogger("bamf.worker")
_stopping = False


def _job_logger(job_id: int) -> tuple[logging.Logger, logging.Handler]:
    logger = logging.getLogger(f"bamf.job.{job_id}")
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(jobs.log_path(job_id), encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
    logger.addHandler(handler)  # also propagates to the worker's own output
    return logger, handler


def process(job) -> None:
    job_log, handler = _job_logger(job["id"])
    try:
        job_log.info("Job %d: %s -> %s", job["id"], job["filename"], job["genre"])
        result = import_zip(Path(job["zip_path"]), job["filename"], job["genre"],
                            job["id"], job_log, force=bool(job["force"]))
        jobs.update(job["id"], status=result.status, artist=result.artist,
                    album=result.album, dest=str(result.dest), message=result.message)
        if result.status == "done":
            jobs.delete_upload(job["zip_path"])
        job_log.info(result.message)
    except ImportFailed as e:
        job_log.error("%s", e)
        jobs.update(job["id"], status="failed", message=str(e))
    except Exception as e:
        job_log.exception("Unexpected error")
        jobs.update(job["id"], status="failed", message=f"Unexpected error: {e}")
    finally:
        job_log.removeHandler(handler)
        handler.close()


def run_once() -> bool:
    """Process one queued job. Returns False if the queue was empty."""
    job = jobs.claim_next()
    if job is None:
        return False
    process(job)
    return True


def main() -> None:
    global _stopping
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

    def stop(*_):
        global _stopping
        _stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    config.ensure_dirs()
    if n := jobs.requeue_interrupted():
        log.info("Re-queued %d job(s) interrupted by the last shutdown.", n)
    log.info("Worker started. Library: %s  Data: %s", config.music_root(), config.data_dir())
    while not _stopping:
        config.heartbeat_path().touch()
        if not run_once():
            time.sleep(POLL_SECONDS)
    log.info("Worker stopped.")


if __name__ == "__main__":
    main()
