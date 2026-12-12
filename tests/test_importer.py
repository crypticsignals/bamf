import itertools

import pytest

from bamf import config, importer, jobs, worker
from bamf.tags import read_tags
from conftest import LOG, album

_ids = itertools.count(1)


def run(zip_path, genre, force=False):
    return importer.import_zip(zip_path, zip_path.name, genre, next(_ids), LOG, force=force)


def test_files_album_with_chosen_genre(make_zip):
    z = make_zip("Invent Animate - Heavener.zip", {
        **album("Invent Animate", "Heavener", genre="Rock"),
        "cover.jpg": b"\xff\xd8 fake jpeg",
        "info.txt": b"junk",
    })
    result = run(z, "Metalcore")
    dest = config.music_root() / "Metal/Metalcore/Invent Animate - Heavener"
    assert result.status == "done" and result.dest == dest
    tracks = sorted(p.name for p in dest.glob("*.flac"))
    assert tracks == ["01 - Track 1.flac", "02 - Track 2.flac", "03 - Track 3.flac"]
    assert all(read_tags(p)["genre"] == "Metalcore" for p in dest.glob("*.flac"))
    assert (dest / "cover.jpg").exists()
    assert not (dest / "info.txt").exists()


def test_second_album_by_artist_is_not_nested(make_zip):
    run(make_zip("a.zip", album("Deftones", "White Pony")), "Alternative Metal")
    run(make_zip("b.zip", album("Deftones", "Diamond Eyes")), "Alternative Metal")
    genre_dir = config.music_root() / "Metal/Alternative Metal"
    assert sorted(p.name for p in genre_dir.iterdir()) == [
        "Deftones - Diamond Eyes", "Deftones - White Pony"]


def test_similar_artist_name_is_not_matched(make_zip):
    run(make_zip("a.zip", album("Glow", "Something")), "Shoegaze")
    result = run(make_zip("b.zip", album("Low", "Double Negative")), "Rock")
    assert result.dest == config.music_root() / "Rock/Low - Double Negative"


def test_multi_disc_keeps_every_track(make_zip):
    entries = {**album("Band", "Long One", n=2, prefix="Long One/CD1/"),
               **album("Band", "Long One", n=2, prefix="Long One/CD2/")}
    result = run(make_zip("Band - Long One.zip", entries), "Rock")
    files = sorted(p.relative_to(result.dest).as_posix() for p in result.dest.rglob("*.flac"))
    assert files == ["CD1/01 - Track 1.flac", "CD1/02 - Track 2.flac",
                     "CD2/01 - Track 1.flac", "CD2/02 - Track 2.flac"]


def test_mp3_tags_are_read(make_zip):
    result = run(make_zip("whatever.zip", album("Hum", "Downward Is Heavenward", ext="mp3")),
                 "Shoegaze")
    assert result.dest.name == "Hum - Downward Is Heavenward"
    assert all(read_tags(p)["genre"] == "Shoegaze" for p in result.dest.glob("*.mp3"))


def test_album_artist_beats_featured_track_artist(make_zip):
    entries = album("Main Act", "Record", n=3, albumartist="Main Act")
    first = next(iter(entries))
    entries[first]["artist"] = "Main Act feat. Guest"
    result = run(make_zip("x.zip", entries), "Rock")
    assert result.dest.name == "Main Act - Record"


def test_untagged_album_uses_zip_name(make_zip):
    entries = {"01.flac": {}, "02.flac": {}}
    result = run(make_zip("Some Band - Some Album.zip", entries), "Unknown")
    assert result.dest.name == "Some Band - Some Album"


def test_duplicate_is_reported_and_force_imports_a_copy(make_zip):
    first = run(make_zip("a.zip", album("Hum", "You'd Prefer an Astronaut")), "Shoegaze")
    again = make_zip("b.zip", album("Hum", "You'd Prefer an Astronaut"))
    dup = run(again, "Rock")
    assert dup.status == "duplicate" and dup.dest == first.dest
    assert not (config.music_root() / "Rock").exists()
    forced = run(again, "Shoegaze", force=True)
    assert forced.dest.name == "Hum - You'd Prefer an Astronaut (2)"


def test_existing_artist_folder_is_used(make_zip):
    artist_dir = config.music_root() / "Metal/Metalcore/Invent Animate"
    artist_dir.mkdir(parents=True)
    result = run(make_zip("x.zip", album("Invent Animate", "Heavener")), "Metalcore")
    assert result.dest == artist_dir / "Heavener"


def test_unsafe_zip_is_rejected(make_zip):
    z = make_zip("evil.zip", {"../escape.flac": {"artist": "x"}})
    with pytest.raises(importer.ImportFailed, match="unsafe path"):
        run(z, "Rock")


def test_genre_suggestions(make_zip):
    z = make_zip("new.zip", album("Invent Animate", "Greyview", genre="Rock"))
    info = importer.inspect_zip(z, z.name)
    assert (info.artist, info.album, len(info.tracks)) == ("Invent Animate", "Greyview", 3)
    assert importer.suggest_genre(info)[0] == "Rock"  # nothing in library yet: use the tag

    run(make_zip("old.zip", album("Invent Animate", "Heavener")), "Metalcore")
    genre, reason = importer.suggest_genre(info)
    assert genre == "Metalcore" and "already has albums" in reason


def test_worker_imports_queue_and_keeps_failed_zips(make_zip):
    good = make_zip("good.zip", album("Hum", "Electra 2000"))
    bad = config.data_dir() / "bad.zip"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"not a zip")

    good_id = jobs.stage("good.zip", good)
    bad_id = jobs.stage("bad.zip", bad)
    jobs.queue(good_id, "Shoegaze")
    jobs.queue(bad_id, "Rock")

    assert worker.run_once() and worker.run_once() and not worker.run_once()
    assert jobs.get(good_id)["status"] == "done" and not good.exists()
    assert jobs.get(bad_id)["status"] == "failed" and bad.exists()
    assert "Not a valid zip" in jobs.get(bad_id)["message"]
    assert jobs.log_path(good_id).read_text().count("Filed to") == 1


def test_interrupted_jobs_are_requeued(make_zip):
    job_id = jobs.stage("x.zip", make_zip("x.zip", album("A", "B")))
    jobs.queue(job_id, "Rock")
    assert jobs.claim_next()["id"] == job_id
    assert jobs.requeue_interrupted() == 1
    assert jobs.get(job_id)["status"] == "queued"
