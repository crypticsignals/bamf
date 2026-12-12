#!/usr/bin/env bash
set -euo pipefail

ZIP_PATH="${1:?zip path required}"
CHOSEN_GENRE="${2:-}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROC_DIR="${PROJECT_DIR}/processing"
LOG_DIR="${PROJECT_DIR}/logs"
MUSIC_ROOT="${HOME}/music"

genre_path() {
  # Normalize input; keep it simple (case sensitive mapping is fine if your dropdown is consistent)
  local g="$1"
  case "$g" in
    Electronic) echo "${MUSIC_ROOT}/Electronic" ;;
    Instrumental) echo "${MUSIC_ROOT}/Instrumental" ;;
    "Instrumental Metal") echo "${MUSIC_ROOT}/Metal/Instrumental Metal" ;;
    "Progressive Metal") echo "${MUSIC_ROOT}/Metal/Progressive Metal" ;;
    "Black Metal") echo "${MUSIC_ROOT}/Metal/Black Metal" ;;
    "R&B") echo "${MUSIC_ROOT}/R&B" ;;
    Metalcore) echo "${MUSIC_ROOT}/Metal/Metalcore" ;;
    Deathcore) echo "${MUSIC_ROOT}/Metal/Deathcore" ;;
    "Progressive Metal") echo "${MUSIC_ROOT}/Metal/Progressive Metal" ;;
    "Alternative Rock") echo "${MUSIC_ROOT}/Rock/Alternative Rock" ;;
    Grunge) echo "${MUSIC_ROOT}/Rock/Grunge" ;;
    "Post-Grunge") echo "${MUSIC_ROOT}/Rock/Post-Grunge" ;;
    "Hard Rock") echo "${MUSIC_ROOT}/Rock/Hard Rock" ;;
    "Progressive Rock") echo "${MUSIC_ROOT}/Rock/Progressive Rock" ;;
    Shoegaze) echo "${MUSIC_ROOT}/Shoegaze" ;;
    EDM) echo "${MUSIC_ROOT}/Electronic/EDM" ;;
    House) echo "${MUSIC_ROOT}/Electronic/House" ;;
    "Dream Pop") echo "${MUSIC_ROOT}/Electronic/Dream Pop" ;;
    "Country") echo "${MUSIC_ROOT}/Country" ;;
    "Folk Rock") echo "${MUSIC_ROOT}/Rock/Folk Rock" ;;
    "Alternative Metal") echo "${MUSIC_ROOT}/Metal/Alternative Metal" ;;
    "Hardcore") echo "${MUSIC_ROOT}/Metal/Hardcore" ;;
    "Video Game Soundtrack") echo "${MUSIC_ROOT}/Game OSTs" ;;
    # Add more mappings as you like:
    # Shoegaze) echo "${MUSIC_ROOT}/Rock/Shoegaze" ;;
    # Soundtrack) echo "${MUSIC_ROOT}/Soundtracks" ;;
    *)
      echo "${MUSIC_ROOT}/${g}"
      ;;
  esac
}

mkdir -p "$PROC_DIR" "$LOG_DIR" "$MUSIC_ROOT"
LOG_FILE="${LOG_DIR}/bamf-$(date +%F).log"

log() { echo "[$(date +'%F %T')] $*" | tee -a "$LOG_FILE" >&2; }
die() { log "ERROR: $*"; exit 1; }

HAS_METAFLAC=0
command -v metaflac >/dev/null 2>&1 && HAS_METAFLAC=1
HAS_EYED3=0
command -v eyeD3   >/dev/null 2>&1 && HAS_EYED3=1
command -v rsgain   >/dev/null 2>&1 || die "rsgain not found."
command -v unzip    >/dev/null 2>&1 || die "unzip not found."

# Step 1/2: processing directory exists; zip already moved here by Streamlit
[[ -f "$ZIP_PATH" ]] || die "zip not found: $ZIP_PATH"
[[ "$ZIP_PATH" == *.zip ]] || die "only .zip allowed"

# --- Safe unzip: block Zip Slip and weird paths ---
# Reject entries with absolute paths or .. components
if unzip -Z1 "$ZIP_PATH" | grep -E '(^/|^\.\.|/\.\./)' >/dev/null; then
  die "zip contains unsafe paths (zip slip)."
fi

WORK_DIR="$(mktemp -d "${PROC_DIR}/work.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

log "Extracting: $(basename "$ZIP_PATH") -> $WORK_DIR"
unzip -q "$ZIP_PATH" -d "$WORK_DIR"

# Step 4/5: normalize “other site” structure to bandcamp-like
# If extraction yields one directory + maybe a text file, flatten it.
shopt -s nullglob
top_items=("$WORK_DIR"/*)
if [[ ${#top_items[@]} -eq 1 && -d "${top_items[0]}" ]]; then
  inner_dir="${top_items[0]}"
  log "Single top-level directory detected; flattening: $(basename "$inner_dir")"
  # Move audio + images out; delete stray .txt/.nfo/.url/etc
  find "$inner_dir" -maxdepth 1 -type f \( -iname "*.flac" -o -iname "*.mp3" -o -iname "*.m4a" -o -iname "*.wav" -o -iname "*.ogg" -o -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" \) -print0 \
    | xargs -0 -I{} mv -n "{}" "$WORK_DIR"/
  find "$WORK_DIR" -maxdepth 1 -type f \( -iname "*.txt" -o -iname "*.nfo" -o -iname "*.url" \) -delete || true
fi

# Step 6: detect album/artist via metaflac from first FLAC found anywhere (case-insensitive keys)
ARTIST=""
ALBUM=""
TAG_GENRE=""

first_flac="$(find "$WORK_DIR" -type f -iname "*.flac" | head -n 1 || true)"

if [[ -z "$first_flac" ]]; then
  log "No FLAC files found after extraction. Cannot read tags with metaflac."
else
  command -v metaflac >/dev/null 2>&1 || die "FLACs detected but 'metaflac' not found in PATH at runtime."
  log "Using first FLAC for tag read: $first_flac"

  # Dump tags for debugging (what the runtime sees)
  log "Tag dump (first 40 lines):"
  metaflac --export-tags-to=- "$first_flac" 2>/dev/null | head -n 40 | while IFS= read -r line; do
    log "  $line"
  done

  # Read a tag key ignoring case by scanning the exported tags
  get_tag_ci() {
    local want="$1" file="$2"
    metaflac --export-tags-to=- "$file" 2>/dev/null \
      | awk -F= -v want="$want" 'BEGIN{IGNORECASE=1}
          $1==want { sub(/^[^=]*=/, "", $0); print $0; exit }'
  }

  ARTIST="$(get_tag_ci "artist" "$first_flac" || true)"
  [[ -n "$ARTIST" ]] || ARTIST="$(get_tag_ci "albumartist" "$first_flac" || true)"
  ALBUM="$(get_tag_ci "album" "$first_flac" || true)"
  TAG_GENRE="$(get_tag_ci "genre" "$first_flac" || true)"

  log "metaflac picked ARTIST='${ARTIST}' ALBUM='${ALBUM}' GENRE='${TAG_GENRE}'"
fi

[[ -n "$ARTIST" ]] || ARTIST="Unknown Artist"
[[ -n "$ALBUM"  ]] || ALBUM="Unknown Album"

log "\"$ALBUM\" by \"$ARTIST\" detected."

# Step 7: chosen genre comes from Streamlit dropdown; if blank fallback to tag genre; else Unknown
FINAL_GENRE="$CHOSEN_GENRE"
[[ -n "$FINAL_GENRE" ]] || FINAL_GENRE="$TAG_GENRE"
[[ -n "$FINAL_GENRE" ]] || FINAL_GENRE="Unknown"

# Optional: enforce GENRE tag on FLACs to match selection
if [[ -n "$first_flac" ]]; then
  log "Setting FLAC GENRE tag to: $FINAL_GENRE"
  while IFS= read -r -d '' f; do
    metaflac --remove-tag=GENRE --set-tag="GENRE=${FINAL_GENRE}" "$f" || true
  done < <(find "$WORK_DIR" -type f -iname "*.flac" -print0)
fi

# Step 8: replaygain
log "Running replaygain: rsgain easy"
( cd "$WORK_DIR" && rsgain easy . ) || die "rsgain failed"

# Step 9: choose destination folder under ~/music
# Prefer: find existing artist folder anywhere under MUSIC_ROOT (maxdepth 2-ish), else use genre folder.
safe_artist="$ARTIST"
safe_album="$ALBUM"
# sanitize slashes
safe_artist="${safe_artist//\//-}"
safe_album="${safe_album//\//-}"

DEST_BASE=""
# try to locate an artist folder already present (case-insensitive)
found_artist_dir="$(find "$MUSIC_ROOT" -mindepth 1 -maxdepth 4 -type d -iname "*$safe_artist*" | head -n 1 || true)"
if [[ -n "$found_artist_dir" ]]; then
  DEST_BASE="$found_artist_dir"
  log "Found existing artist folder: $found_artist_dir"
else
  DEST_BASE="$(genre_path "$FINAL_GENRE")"
  mkdir -p "$DEST_BASE"
  log "No artist folder found; using genre folder: $DEST_BASE"
fi

DEST_DIR="${DEST_BASE}/${safe_artist} - ${safe_album}"
mkdir -p "$DEST_DIR"

log "Moving album to: $DEST_DIR"
# move everything relevant (audio + covers)
find "$WORK_DIR" -maxdepth 2 -type f \( -iname "*.flac" -o -iname "*.mp3" -o -iname "*.m4a" -o -iname "*.wav" -o -iname "*.ogg" -o -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" \) -print0 \
  | xargs -0 -I{} mv -n "{}" "$DEST_DIR"/

log "Done: $DEST_DIR"

# Cleanup: remove processed ZIP
if [[ -f "$ZIP_PATH" ]]; then
  log "Removing processed ZIP: $ZIP_PATH"
  rm -f -- "$ZIP_PATH"
fi
