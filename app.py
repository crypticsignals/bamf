import os
import time
import subprocess
from pathlib import Path
import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parent
QUEUE_DIR = PROJECT_DIR / "queue"
PROC_DIR = PROJECT_DIR / "processing"
LOG_DIR = PROJECT_DIR / "logs"
BASH = PROJECT_DIR / "bamf.sh"

QUEUE_DIR.mkdir(exist_ok=True)
PROC_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

st.set_page_config(page_title="B.A.M.F., the Bulk Automatic Music Filer", page_icon="🎵", layout="centered")
st.title("🎵 B.A.M.F., the Bulk Automatic Music Filer")
st.caption("Zip-only importer for Navidrome")

GENRES = [
    "Alternative Rock", "Alternative Metal", "Black Metal", "Country", "Deathcore", "Dream Pop", "Electronic", "EDM", "Folk Rock", "Grunge", "Hard Rock", "Hardcore", "Instrumental", "Instrumental Metal", "Metalcore", "Post-Grunge", "Progressive Metal", "Progressive Rock", "Shoegaze", "R&B", "Rock", "Unknown", "Soundtrack", "Video Game Soundtrack" 
]

if "queued_names" not in st.session_state:
    st.session_state.queued_names = set()

# UI: upload
uploads = st.file_uploader(
    "Drop .zip files here (multiple supported):",
    type=["zip"],
    accept_multiple_files=True
)

col1, col2 = st.columns(2)
with col1:
    chosen_genre = st.selectbox("Genre to apply (FLAC GENRE tag + folder target):", GENRES, index=0)
with col2:
    auto_run = st.checkbox("Auto-process immediately after queueing", value=False)

def queue_zip(upload):
    name = Path(upload.name).name
    if not name.lower().endswith(".zip"):
        return False, "Only .zip allowed"

    # Prevent double-queue on Streamlit reruns
    if name in st.session_state.queued_names:
        return True, f"Already queued (skipped): {name}"

    dest = QUEUE_DIR / name

    # If it already exists on disk, also skip (safety)
    if dest.exists():
        st.session_state.queued_names.add(name)
        return True, f"Already present in queue (skipped): {name}"

    with open(dest, "wb") as f:
        f.write(upload.getbuffer())

    st.session_state.queued_names.add(name)
    return True, f"Queued: {dest.name}"


if uploads:
    for u in uploads:
        ok, msg = queue_zip(u)
        (st.success if ok else st.error)(msg)

# show queue
queued = sorted(QUEUE_DIR.glob("*.zip"), key=lambda p: p.stat().st_mtime)
st.subheader(f"Queue ({len(queued)})")

if queued:
    for p in queued:
        st.write(f"• {p.name}")
else:
    st.write("Queue is empty.")

run_now = st.button("Process queue", type="primary", disabled=(len(queued) == 0))

def process_one(zip_path: Path, genre: str):
    # Move into processing
    proc_zip = PROC_DIR / zip_path.name
    zip_path.rename(proc_zip)

    # Run bash
    cmd = [str(BASH), str(proc_zip.resolve()), genre]
    completed = subprocess.run(cmd, capture_output=True, text=True)

    # Keep logs visible
    st.code(completed.stdout or "", language="text")
    if completed.returncode != 0:
        st.error("Failed.")
        st.code(completed.stderr or "", language="text")
        return False
    else:
        st.success("Processed successfully.")
        return True

if auto_run and queued:
    run_now = True

if run_now:
    st.divider()
    st.subheader("Processing output")
    for zp in list(queued):
        st.write(f"### {zp.name}")
        ok = process_one(zp, chosen_genre)
        if not ok:
            st.stop()
