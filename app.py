"""B.A.M.F. web page: upload zips, pick a genre for each, watch the worker file them.

The importing itself happens in the worker (bamf/worker.py), so closing this
tab never interrupts an import.
"""

import shutil
import time
import uuid
from pathlib import Path

import streamlit as st

from bamf import config, importer, jobs

GENRE_NAMES = list(config.GENRES)
STATUS_ICON = {"done": "✅", "duplicate": "🔁", "failed": "❌", "queued": "⏳", "running": "⚙️"}

st.set_page_config(page_title="B.A.M.F., the Bulk Automatic Music Filer",
                   page_icon="🎵", layout="centered")
st.title("🎵 B.A.M.F., the Bulk Automatic Music Filer")
st.caption(f"Album zips → `{config.music_root()}` for Navidrome")
config.ensure_dirs()


# ---------------------------------------------------------------- upload


def stage_upload(upload) -> None:
    name = Path(upload.name).name
    folder = config.uploads_dir() / uuid.uuid4().hex
    folder.mkdir(parents=True)
    path = folder / name
    with open(path, "wb") as out:
        shutil.copyfileobj(upload, out, 1024 * 1024)
    try:
        info = importer.inspect_zip(path, name)
    except importer.ImportFailed as e:
        job_id = jobs.stage(name, path)
        jobs.update(job_id, status="failed", message=str(e))
        return
    genre, reason = importer.suggest_genre(info)
    existing = importer.find_existing_album(info.artist, info.album)
    jobs.stage(
        name, path,
        artist=info.artist, album=info.album, tag_genre=info.tag_genre,
        track_count=len(info.tracks), suggested_genre=genre, suggest_reason=reason,
        message=f"Already in library at {existing}" if existing else None,
    )


st.session_state.setdefault("uploader_key", 0)
uploads = st.file_uploader("Drop album zips here", type=["zip"], accept_multiple_files=True,
                           key=f"uploader-{st.session_state.uploader_key}")
if uploads:
    with st.spinner("Reading tags…"):
        for u in uploads:
            stage_upload(u)
    # A fresh uploader, so these files aren't staged again on the next rerun.
    st.session_state.uploader_key += 1
    st.rerun()


# ---------------------------------------------------------------- choose genres

staged = [j for j in jobs.active() if j["status"] == "staged"]
if staged:
    st.subheader(f"Choose genres ({len(staged)})")

    def chosen(job) -> str | None:
        # Before its selectbox first renders, a card's choice is its suggestion.
        return st.session_state.get(f"genre-{job['id']}", job["suggested_genre"])

    ready = [j for j in staged if chosen(j)]
    if len(staged) > 1 and st.button(f"Queue all with a genre ({len(ready)})",
                                     type="primary", disabled=not ready):
        for j in ready:
            jobs.queue(j["id"], chosen(j))
        st.rerun()

    for job in staged:
        with st.container(border=True):
            st.markdown(f"**{job['artist']} — {job['album']}**")
            st.caption(f"{job['filename']} · {job['track_count']} tracks · "
                       f"genre tag in files: {job['tag_genre'] or 'none'}")
            if job["message"]:
                st.warning(job["message"], icon="🔁")
            suggested = job["suggested_genre"]
            st.selectbox(
                "Genre", GENRE_NAMES,
                index=GENRE_NAMES.index(suggested) if suggested in GENRE_NAMES else None,
                placeholder="Choose a genre…", key=f"genre-{job['id']}",
            )
            if job["suggest_reason"]:
                st.caption(f"Suggested because {job['suggest_reason']}.")
            left, right = st.columns(2)
            if left.button("Queue", key=f"queue-{job['id']}", type="primary",
                           disabled=not chosen(job), width="stretch"):
                jobs.queue(job["id"], chosen(job), force=bool(job["message"]))
                st.rerun()
            if right.button("Discard", key=f"discard-{job['id']}", width="stretch"):
                jobs.remove(job["id"])
                st.rerun()


# ---------------------------------------------------------------- progress and history


def read_log(job_id: int, tail: int | None = None) -> str:
    path = jobs.log_path(job_id)
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-tail:] if tail else lines)


def worker_alive() -> bool:
    beat = config.heartbeat_path()
    return beat.exists() and time.time() - beat.stat().st_mtime < 15


@st.fragment(run_every=3)
def progress() -> None:
    active = [j for j in jobs.active() if j["status"] in ("queued", "running")]
    if active:
        st.subheader(f"Importing ({len(active)})")
        if not any(j["status"] == "running" for j in active) and not worker_alive():
            st.error("The worker isn't running, so nothing will be imported. "
                     "Check `systemctl --user status bamf-worker`.")
        for job in active:
            label = f"{job['artist']} — {job['album']}" if job["artist"] else job["filename"]
            st.markdown(f"{STATUS_ICON[job['status']]} **{label}** → {job['genre']}")
            if job["status"] == "running":
                st.code(read_log(job["id"], tail=12) or "Starting…", language="text")

    done = jobs.history()
    if not done:
        return
    st.subheader("History")
    for job in done:
        label = f"{job['artist']} — {job['album']}" if job["artist"] else job["filename"]
        with st.container(border=True):
            st.markdown(f"{STATUS_ICON.get(job['status'], '')} **{label}**"
                        + (f" → {job['genre']}" if job["genre"] else ""))
            if job["message"]:
                st.caption(job["message"])
            with st.expander("Log"):
                st.code(read_log(job["id"]) or "No log.", language="text")
            cols = st.columns(3)
            if job["status"] == "failed" and job["genre"]:
                if cols[0].button("Retry", key=f"retry-{job['id']}", width="stretch"):
                    jobs.queue(job["id"], job["genre"], force=bool(job["force"]))
                    st.rerun(scope="fragment")
            if job["status"] == "duplicate":
                if cols[0].button("Import anyway", key=f"force-{job['id']}",
                                  width="stretch"):
                    jobs.queue(job["id"], job["genre"], force=True)
                    st.rerun(scope="fragment")
            remove_label = "Delete zip" if job["status"] in ("failed", "duplicate") else "Clear"
            if cols[2].button(remove_label, key=f"remove-{job['id']}", width="stretch"):
                jobs.remove(job["id"])
                st.rerun(scope="fragment")


progress()
