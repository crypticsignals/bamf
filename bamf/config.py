"""Paths and the genre table. Everything else reads its settings from here.

Override paths with environment variables (see bamf.service):
  BAMF_MUSIC_ROOT  library root Navidrome scans          (default ~/music)
  BAMF_DATA_DIR    uploads, work dirs, logs, job database (default <project>/data)
  BAMF_RSGAIN      ReplayGain command; empty to skip     (default "rsgain")
"""

import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


def music_root() -> Path:
    return Path(os.environ.get("BAMF_MUSIC_ROOT", Path.home() / "music")).expanduser()


def data_dir() -> Path:
    return Path(os.environ.get("BAMF_DATA_DIR", PROJECT_DIR / "data")).expanduser()


def uploads_dir() -> Path:
    return data_dir() / "uploads"


def work_dir() -> Path:
    return data_dir() / "work"


def logs_dir() -> Path:
    return data_dir() / "logs"


def db_path() -> Path:
    return data_dir() / "bamf.db"


def heartbeat_path() -> Path:
    """Touched by the worker on every loop so the web page can tell it's alive."""
    return data_dir() / "worker.heartbeat"


def rsgain_cmd() -> str:
    return os.environ.get("BAMF_RSGAIN", "rsgain")


def ensure_dirs() -> None:
    for d in (uploads_dir(), work_dir(), logs_dir()):
        d.mkdir(parents=True, exist_ok=True)


# Genre shown in the dropdown -> folder under the music root.
# This is the only place genres are defined: add one here and it shows up in
# the UI and files to the right place.
GENRES: dict[str, str] = {
    "Alternative Metal": "Metal/Alternative Metal",
    "Alternative Rock": "Rock/Alternative Rock",
    "Black Metal": "Metal/Black Metal",
    "Country": "Country",
    "Deathcore": "Metal/Deathcore",
    "Dream Pop": "Electronic/Dream Pop",
    "EDM": "Electronic/EDM",
    "Electronic": "Electronic",
    "Folk Rock": "Rock/Folk Rock",
    "Grunge": "Rock/Grunge",
    "Hard Rock": "Rock/Hard Rock",
    "Hardcore": "Metal/Hardcore",
    "House": "Electronic/House",
    "Instrumental": "Instrumental",
    "Instrumental Metal": "Metal/Instrumental Metal",
    "Metalcore": "Metal/Metalcore",
    "Post-Grunge": "Rock/Post-Grunge",
    "Progressive Metal": "Metal/Progressive Metal",
    "Progressive Rock": "Rock/Progressive Rock",
    "R&B": "R&B",
    "Rock": "Rock",
    "Shoegaze": "Shoegaze",
    "Soundtrack": "Soundtrack",
    "Video Game Soundtrack": "Game OSTs",
    "Unknown": "Unknown",
}


def genre_folder(genre: str) -> Path:
    if genre not in GENRES:
        raise ValueError(f"Unknown genre: {genre!r}")
    return music_root() / GENRES[genre]


def genre_for_folder(folder: Path) -> str | None:
    """Reverse lookup: which genre does this library folder belong to?"""
    try:
        rel = folder.relative_to(music_root()).as_posix()
    except ValueError:
        return None
    for name, path in GENRES.items():
        if path == rel:
            return name
    return None


def match_genre(text: str | None) -> str | None:
    """Map a free-text genre tag onto a known genre, ignoring case."""
    if not text:
        return None
    wanted = text.strip().casefold()
    for name in GENRES:
        if name.casefold() == wanted:
            return name
    return None
