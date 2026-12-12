import logging
import shutil
import subprocess
import zipfile
from pathlib import Path

import mutagen
import pytest

LOG = logging.getLogger("bamf.test")


@pytest.fixture(scope="session")
def base_audio(tmp_path_factory) -> dict[str, Path]:
    """One short silent file per format, generated once with ffmpeg."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is needed to generate test audio")
    out = tmp_path_factory.mktemp("base")
    files = {}
    for ext in ("flac", "mp3"):
        path = out / f"silence.{ext}"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
             "anullsrc=r=44100:cl=stereo", "-t", "0.2", str(path)],
            check=True,
        )
        files[ext] = path
    return files


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("BAMF_MUSIC_ROOT", str(tmp_path / "music"))
    monkeypatch.setenv("BAMF_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BAMF_RSGAIN", "")
    (tmp_path / "music").mkdir()
    return tmp_path


@pytest.fixture
def make_zip(tmp_path, base_audio):
    """make_zip("Artist - Album.zip", {"01.flac": {"artist": ...}, "cover.jpg": b"..."})"""

    def build(name: str, entries: dict) -> Path:
        src = tmp_path / "src" / name
        src.mkdir(parents=True)
        zip_path = tmp_path / "zips" / name
        zip_path.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(zip_path, "w") as zf:
            for arcname, content in entries.items():
                if isinstance(content, bytes):
                    zf.writestr(arcname, content)
                    continue
                file = src / arcname.replace("/", "__")
                shutil.copy(base_audio[Path(arcname).suffix[1:]], file)
                audio = mutagen.File(file, easy=True)
                if audio.tags is None:
                    audio.add_tags()
                for key, value in content.items():
                    audio.tags[key] = [value]
                audio.save()
                zf.write(file, arcname)
        return zip_path

    return build


def album(artist, album, n=3, ext="flac", prefix="", **extra) -> dict:
    return {
        f"{prefix}{i:02d} - Track {i}.{ext}": {
            "artist": artist, "album": album, "title": f"Track {i}",
            "tracknumber": str(i), **extra,
        }
        for i in range(1, n + 1)
    }
