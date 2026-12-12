"""Read and write tags the same way for FLAC, MP3, M4A, Ogg and Opus."""

from pathlib import Path

import mutagen

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".ogg", ".opus", ".wav"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}

FIELDS = ("albumartist", "artist", "album", "genre", "title", "tracknumber", "discnumber")


def is_audio(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTS


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


def _open(path: Path):
    try:
        return mutagen.File(path, easy=True)
    except mutagen.MutagenError:
        return None


def read_tags(path: Path) -> dict[str, str]:
    """Return the fields in FIELDS that the file has, first value of each."""
    audio = _open(path)
    out: dict[str, str] = {}
    if audio is None or audio.tags is None:
        return out
    for field in FIELDS:
        try:
            values = audio.tags.get(field)
        except (KeyError, ValueError):
            values = None
        if values:
            value = str(values[0]).strip()
            if value:
                out[field] = value
    return out


def set_genre(path: Path, genre: str) -> bool:
    """Replace the file's genre tag. Returns False if the format can't be tagged."""
    audio = _open(path)
    if audio is None:
        return False
    if audio.tags is None:
        try:
            audio.add_tags()
        except Exception:
            return False
    try:
        audio.tags["genre"] = [genre]
        audio.save()
    except Exception:
        return False
    return True
