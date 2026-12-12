# bamf

B.A.M.F., the Bulk Automatic Music Filer: a genre-based music importer for Navidrome.

Much of this code was AI-Generated, but human-tested and it works great.

## Pre-existing Philosophies
1. This script works great for my setup, where I have all my music sorted under a scheme like this: `~/music/genre/artist/album`, so tweak it to your needs if your layout is something different.
2. I often disagree with how music providers put music into a genre; for example, Invent Animate is not a rock band so instead of having the file dictate what genre folder it goes to with its tags, this program allows the user to choose which genre it goes into.

## How It Works

Once the server is set up and started, the user can upload album zips in a browser tab, pick a genre for each, and a background worker files them into the library:

1. Unzips safely (no paths outside the work folder, no zip bombs).
2. Reads tags from every track (FLAC, MP3, M4A, Ogg, Opus) and picks the album artist, falling back to `Artist - Album.zip` from the filename.
3. Writes the genre you chose into every track, replacing whatever the
   source tagged.
4. Runs ReplayGain with `rsgain easy`.
5. Copies the album to `<genre folder>/Artist - Album`, or into
   `<genre folder>/Artist/Album` when that artist folder already exists, then checks every file arrived before deleting the zip.

When you upload, the page will suggest a genre where that artist's other albums already live, or else the files' own genre tag if it matches one of yours. The suggestion is only a starting point to save you a few clicks and you always choose. Albums already in the library are flagged before you queue them. Failed imports keep their zip and log, with a Retry button.

**Genres and their folders are defined in one place: `GENRES` in `bamf/config.py`.** If your setup differs from mine, you’ll need to reconfigure where things go there.

## Files & Functions

- `app.py`: the Streamlit page.
- `bamf/worker.py`: imports queued jobs one at a time, independent of the browser.
- `bamf/importer.py`: unzip, tags, destination, duplicate check, copy.
- `bamf/jobs.py`: the job list (SQLite in `data/bamf.db`).
- `data/`: uploads, work folders, per-job logs. Not in git.

## Install on the server

Needs Python 3.10+ and `rsgain`.

```bash
cd ~/Programming/bamf
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp bamf.service bamf-worker.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now bamf.service bamf-worker.service
```

User services only run while you're logged in unless lingering is on:
`loginctl enable-linger $USER`.

Settings (set with `Environment=` in the unit files):

| Variable | Default | |
|---|---|---|
| `BAMF_MUSIC_ROOT` | `~/music` | Library root Navidrome scans |
| `BAMF_DATA_DIR` | `./data` | Uploads, logs, job database |
| `BAMF_RSGAIN` | `rsgain` | ReplayGain command; empty skips it |

Logs: `journalctl --user -u bamf-worker -f`

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/pytest
```

The tests generate small FLAC and MP3 files, so they need `ffmpeg`.
