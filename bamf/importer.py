"""Turn an album zip into a folder in the library.

Steps: extract safely -> find the tracks -> read tags -> set the chosen genre
-> ReplayGain -> copy into a hidden folder next to the destination -> check
every file arrived -> rename into place. The zip is only deleted by the caller
once this returns "done", so a failure never loses anything.
"""

import logging
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import config
from .tags import is_audio, is_image, read_tags, set_genre

UNKNOWN_ARTIST = "Unknown Artist"
UNKNOWN_ALBUM = "Unknown Album"
MAX_UNZIPPED_BYTES = 20 * 1024**3  # refuse zip bombs
LIBRARY_SCAN_DEPTH = 4
COVER_STEMS = ("cover", "folder", "front")


class ImportFailed(Exception):
    """An album that can't be imported; the message is shown in the UI."""


@dataclass
class AlbumInfo:
    artist: str
    album: str
    tag_genre: str | None
    root: Path | None = None
    tracks: list[Path] = field(default_factory=list)  # relative to root
    cover: Path | None = None  # relative to root


@dataclass
class Result:
    status: str  # "done" or "duplicate"
    artist: str
    album: str
    dest: Path
    message: str


# ---------------------------------------------------------------- names


def safe_name(text: str) -> str:
    """Make text usable as one folder name."""
    cleaned = text.replace("/", "-").replace("\0", "").strip().strip(".").strip()
    return cleaned[:200] or "Untitled"


def album_folder_name(artist: str, album: str) -> str:
    return f"{safe_name(artist)} - {safe_name(album)}"


def names_from_zip(zip_name: str) -> tuple[str | None, str | None]:
    """Bandcamp names downloads 'Artist - Album.zip'; use that when tags are empty."""
    stem = Path(zip_name).stem
    if " - " in stem:
        artist, album = stem.split(" - ", 1)
        return artist.strip() or None, album.strip() or None
    return None, stem.strip() or None


# ---------------------------------------------------------------- zip handling


def _member_path(info: zipfile.ZipInfo) -> PurePosixPath:
    path = PurePosixPath(info.filename.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts:
        raise ImportFailed(f"Zip contains an unsafe path: {info.filename}")
    return path


def _skip_member(path: PurePosixPath) -> bool:
    return any(part == "__MACOSX" or part.startswith(".") for part in path.parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


def safe_extract(zip_path: Path, dest: Path, log: logging.Logger) -> None:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise ImportFailed(f"Not a valid zip file: {e}") from e
    with zf:
        members = zf.infolist()
        if sum(m.file_size for m in members) > MAX_UNZIPPED_BYTES:
            raise ImportFailed("Zip would unpack to more than 20 GB; refusing.")
        for info in members:
            path = _member_path(info)
            if info.is_dir() or _skip_member(path):
                continue
            if _is_symlink(info):
                log.warning("Skipping symlink in zip: %s", info.filename)
                continue
            target = dest.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)


# ---------------------------------------------------------------- reading the album


def pick_artist(all_tags: list[dict[str, str]]) -> str | None:
    """Album artist if tagged; otherwise the main track artist.

    A track tagged 'Band feat. Someone' shouldn't decide where the album goes.
    """
    album_artists = Counter(t["albumartist"] for t in all_tags if "albumartist" in t)
    if album_artists:
        return album_artists.most_common(1)[0][0]
    artists = Counter(t["artist"] for t in all_tags if "artist" in t)
    if not artists:
        return None
    top, count = artists.most_common(1)[0]
    if len(artists) == 1 or count * 2 >= len(all_tags):
        return top
    return "Various Artists"


def _most_common(all_tags: list[dict[str, str]], key: str) -> str | None:
    values = Counter(t[key] for t in all_tags if key in t)
    return values.most_common(1)[0][0] if values else None


def _pick_cover(root: Path) -> Path | None:
    images = [p for p in root.rglob("*") if p.is_file() and is_image(p)]
    if not images:
        return None

    def rank(p: Path):
        depth = len(p.relative_to(root).parts)
        named = p.stem.casefold() in COVER_STEMS
        return (not named, depth, -p.stat().st_size)

    return min(images, key=rank).relative_to(root)


def read_album(extracted: Path, zip_name: str) -> AlbumInfo:
    tracks = sorted(p for p in extracted.rglob("*") if p.is_file() and is_audio(p))
    if not tracks:
        raise ImportFailed("No audio files found in the zip.")
    # The album's root is the deepest folder holding every track. That drops a
    # wrapper folder but keeps CD1/CD2 subfolders, so same-named tracks on
    # different discs can't collide.
    root = Path(os.path.commonpath([t.parent for t in tracks]))
    all_tags = [read_tags(t) for t in tracks]
    zip_artist, zip_album = names_from_zip(zip_name)
    return AlbumInfo(
        artist=pick_artist(all_tags) or zip_artist or UNKNOWN_ARTIST,
        album=_most_common(all_tags, "album") or zip_album or UNKNOWN_ALBUM,
        tag_genre=_most_common(all_tags, "genre"),
        root=root,
        tracks=[t.relative_to(root) for t in tracks],
        cover=_pick_cover(root),
    )


def inspect_zip(zip_path: Path, zip_name: str) -> AlbumInfo:
    """Quick look at an upload for the UI: tags of the first track only."""
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        raise ImportFailed(f"Not a valid zip file: {e}") from e
    with zf:
        audio = sorted(
            (m for m in zf.infolist() if not m.is_dir()
             and not _skip_member(_member_path(m)) and is_audio(Path(m.filename))),
            key=lambda m: m.filename,
        )
        if not audio:
            raise ImportFailed("No audio files found in the zip.")
        first = audio[0]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / ("track" + Path(first.filename).suffix.lower())
            with zf.open(first) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            tags = read_tags(target)
    zip_artist, zip_album = names_from_zip(zip_name)
    info = AlbumInfo(
        artist=tags.get("albumartist") or tags.get("artist") or zip_artist or UNKNOWN_ARTIST,
        album=tags.get("album") or zip_album or UNKNOWN_ALBUM,
        tag_genre=tags.get("genre"),
    )
    info.tracks = [Path(m.filename) for m in audio]
    return info


# ---------------------------------------------------------------- the library


def _library_dirs():
    root = config.music_root()
    if not root.is_dir():
        return
    base_depth = len(root.parts)
    for dirpath, dirnames, _ in os.walk(root):
        depth = len(Path(dirpath).parts) - base_depth
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        if depth >= LIBRARY_SCAN_DEPTH:
            dirnames[:] = []
        for d in dirnames:
            yield Path(dirpath) / d


def _known(artist: str, album: str) -> bool:
    return artist != UNKNOWN_ARTIST and album != UNKNOWN_ALBUM


def find_existing_album(artist: str, album: str) -> Path | None:
    """An exact 'Artist - Album' folder anywhere, or 'Artist/Album'."""
    if not _known(artist, album):
        return None
    flat = album_folder_name(artist, album).casefold()
    a, b = safe_name(artist).casefold(), safe_name(album).casefold()
    for d in _library_dirs():
        name = d.name.casefold()
        if name == flat or (name == b and d.parent.name.casefold() == a):
            return d
    return None


def artist_genres(artist: str) -> Counter:
    """Genres the artist's existing albums are filed under."""
    found: Counter = Counter()
    if artist == UNKNOWN_ARTIST:
        return found
    prefix = safe_name(artist).casefold() + " - "
    exact = safe_name(artist).casefold()
    for d in _library_dirs():
        name = d.name.casefold()
        if name.startswith(prefix):
            genre = config.genre_for_folder(d.parent)
        elif name == exact:
            genre = config.genre_for_folder(d.parent)
        else:
            continue
        if genre:
            found[genre] += 1
    return found


def suggest_genre(info: AlbumInfo) -> tuple[str | None, str]:
    """A starting point for the dropdown, and why. You still choose."""
    where = artist_genres(info.artist)
    if where:
        genre = where.most_common(1)[0][0]
        return genre, f"{info.artist} already has albums in {genre}"
    tagged = config.match_genre(info.tag_genre)
    if tagged:
        return tagged, "from the files' genre tag"
    return None, ""


def destination(info: AlbumInfo, genre: str) -> Path:
    """Genre/Artist - Album, or Genre/Artist/Album if that artist folder exists."""
    genre_dir = config.genre_folder(genre)
    artist_dir = genre_dir / safe_name(info.artist)
    if info.artist != UNKNOWN_ARTIST and artist_dir.is_dir():
        candidate = artist_dir / safe_name(info.album)
    else:
        candidate = genre_dir / album_folder_name(info.artist, info.album)
    final, n = candidate, 2
    while final.exists():
        final = candidate.with_name(f"{candidate.name} ({n})")
        n += 1
    return final


# ---------------------------------------------------------------- import


def _replaygain(root: Path, log: logging.Logger) -> None:
    cmd = config.rsgain_cmd()
    if not cmd:
        log.info("ReplayGain skipped (BAMF_RSGAIN is empty).")
        return
    log.info("Running ReplayGain: %s easy", cmd)
    try:
        done = subprocess.run([cmd, "easy", str(root)], capture_output=True, text=True)
    except FileNotFoundError as e:
        raise ImportFailed(f"ReplayGain tool not found: {cmd}") from e
    for line in (done.stdout + done.stderr).splitlines():
        if line.strip():
            log.info("  rsgain: %s", line)
    if done.returncode != 0:
        raise ImportFailed(f"rsgain failed with exit code {done.returncode}")


def _copy_verified(info: AlbumInfo, dest: Path, job_id: int, log: logging.Logger) -> None:
    staging = dest.parent / f".bamf-incoming-{job_id}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    # (source file, path inside the album folder)
    plan = [(info.root / rel, rel) for rel in info.tracks]
    if info.cover is not None:
        plan.append((info.root / info.cover, Path("cover" + info.cover.suffix.lower())))
    try:
        for src, rel in plan:
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        for src, rel in plan:
            if (staging / rel).stat().st_size != src.stat().st_size:
                raise ImportFailed(f"Copy check failed for {rel}")
        if dest.exists():
            raise ImportFailed(f"Destination appeared while importing: {dest}")
        staging.rename(dest)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    log.info("Copied and verified %d tracks%s.", len(info.tracks),
             " and cover" if info.cover else "")


def import_zip(zip_path: Path, zip_name: str, genre: str, job_id: int,
               log: logging.Logger, force: bool = False) -> Result:
    if genre not in config.GENRES:
        raise ImportFailed(f"Unknown genre: {genre}")
    config.ensure_dirs()
    work = config.work_dir() / f"job-{job_id}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        log.info("Extracting %s", zip_name)
        safe_extract(zip_path, work, log)
        info = read_album(work, zip_name)
        log.info('Found "%s" by %s: %d tracks, source genre tag: %s',
                 info.album, info.artist, len(info.tracks), info.tag_genre or "none")

        existing = find_existing_album(info.artist, info.album)
        if existing and not force:
            log.info("Already in the library: %s", existing)
            return Result("duplicate", info.artist, info.album, existing,
                          f"Already in library at {existing}")

        log.info("Setting genre tag to %s", genre)
        untagged = [t for t in info.tracks if not set_genre(info.root / t, genre)]
        for t in untagged:
            log.warning("Could not write a genre tag to %s", t)

        _replaygain(info.root, log)

        dest = destination(info, genre)
        dest.parent.mkdir(parents=True, exist_ok=True)
        log.info("Filing into %s", dest)
        _copy_verified(info, dest, job_id, log)
        return Result("done", info.artist, info.album, dest, f"Filed to {dest}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
