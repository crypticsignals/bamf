"""Job list in SQLite, shared by the web app and the worker.

A job's life: staged (uploaded, waiting for you to pick a genre) -> queued ->
running -> done | duplicate | failed. Failed and duplicate jobs keep their zip
so you can retry or import anyway.
"""

import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    zip_path TEXT NOT NULL,
    status TEXT NOT NULL,
    genre TEXT,
    force INTEGER NOT NULL DEFAULT 0,
    artist TEXT,
    album TEXT,
    tag_genre TEXT,
    track_count INTEGER,
    suggested_genre TEXT,
    suggest_reason TEXT,
    dest TEXT,
    message TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""

ACTIVE = ("staged", "queued", "running")


@contextmanager
def connect():
    config.ensure_dirs()
    conn = sqlite3.connect(config.db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def log_path(job_id: int) -> Path:
    return config.logs_dir() / f"job-{job_id}.log"


def stage(filename: str, zip_path: Path, **fields) -> int:
    now = time.time()
    cols = ["filename", "zip_path", "status", "created_at", "updated_at", *fields]
    vals = [filename, str(zip_path), "staged", now, now, *fields.values()]
    with connect() as c:
        cur = c.execute(
            f"INSERT INTO jobs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            vals,
        )
        return cur.lastrowid


def update(job_id: int, **fields) -> None:
    fields["updated_at"] = time.time()
    sets = ", ".join(f"{k} = ?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", [*fields.values(), job_id])


def queue(job_id: int, genre: str, force: bool = False) -> None:
    if genre not in config.GENRES:
        raise ValueError(f"Unknown genre: {genre}")
    update(job_id, status="queued", genre=genre, force=int(force), message=None)


def claim_next() -> sqlite3.Row | None:
    """Atomically take the oldest queued job and mark it running."""
    with connect() as c:
        return c.execute(
            """UPDATE jobs SET status = 'running', updated_at = ?
               WHERE id = (SELECT id FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1)
               RETURNING *""",
            (time.time(),),
        ).fetchone()


def requeue_interrupted() -> int:
    """Jobs left 'running' by a crash or restart go back to the queue."""
    with connect() as c:
        return c.execute(
            "UPDATE jobs SET status = 'queued', updated_at = ? WHERE status = 'running'",
            (time.time(),),
        ).rowcount


def get(job_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def active() -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute(
            f"SELECT * FROM jobs WHERE status IN ({', '.join('?' * len(ACTIVE))}) ORDER BY id",
            ACTIVE,
        ).fetchall()


def history(limit: int = 50) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute(
            f"SELECT * FROM jobs WHERE status NOT IN ({', '.join('?' * len(ACTIVE))}) "
            "ORDER BY updated_at DESC LIMIT ?",
            (*ACTIVE, limit),
        ).fetchall()


def delete_upload(zip_path: str) -> None:
    """Remove an upload's zip and the per-upload folder it lives in."""
    path = Path(zip_path)
    if path.parent.parent == config.uploads_dir():
        shutil.rmtree(path.parent, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def remove(job_id: int) -> None:
    """Forget a job that isn't running, deleting its zip if it still has one."""
    job = get(job_id)
    if job is None or job["status"] == "running":
        return
    delete_upload(job["zip_path"])
    log_path(job_id).unlink(missing_ok=True)
    with connect() as c:
        c.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
