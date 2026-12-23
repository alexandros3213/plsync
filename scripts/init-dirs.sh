#!/usr/bin/env sh
# One-time (and safe-to-repeat) setup before `docker compose up -d`:
#  1. create the bind-mounted folders, owned by PUID:PGID;
#  2. create the master key for the encrypted credential store
#     (./secrets/master.key, outside data/, mounted as a Docker secret);
#  3. check the folder your own slskd downloads into (SLSKD_DOWNLOADS_PATH).
# Run it with:  sh scripts/init-dirs.sh
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "copy .env.example to .env first" >&2; exit 1; }
set -a; . ./.env; set +a

DATA_ROOT=${DATA_ROOT:-./data}
MUSIC_PATH=${MUSIC_PATH:-./data/music}
MASTER_KEY_PATH=${MASTER_KEY_PATH:-./secrets/master.key}
PUID=${PUID:-1000}
PGID=${PGID:-1000}

as_root() { "$@" 2>/dev/null || sudo "$@"; }

# 1. folders -------------------------------------------------------------------
for d in "$DATA_ROOT/worker" "$MUSIC_PATH"; do
  mkdir -p "$d"
done
as_root chown -R "$PUID:$PGID" "$DATA_ROOT"
# Top level only: the music folder may hold your own files, whose ownership
# this script must not rewrite. The worker only needs to create files here.
as_root chown "$PUID:$PGID" "$MUSIC_PATH"

# 2. master key ------------------------------------------------------------------
if [ ! -s "$MASTER_KEY_PATH" ]; then
  mkdir -p "$(dirname "$MASTER_KEY_PATH")"
  umask 077
  # Fernet key: url-safe base64 of 32 random bytes.
  head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '\n' > "$MASTER_KEY_PATH"
  echo "created master key $MASTER_KEY_PATH (back it up; without it stored credentials can't be read)"
fi
as_root chown "$PUID:$PGID" "$MASTER_KEY_PATH"
as_root chmod 600 "$MASTER_KEY_PATH"

# 3. your slskd's downloads folder ------------------------------------------------
# slskd runs in its own container since v4.1 (docs/slskd/README.md). plsync
# picks finished downloads up from the folder slskd downloads into.
if [ -z "${SLSKD_DOWNLOADS_PATH:-}" ]; then
  echo "note: set SLSKD_DOWNLOADS_PATH in .env to the folder your slskd downloads into (see docs/slskd/README.md)" >&2
elif [ ! -d "$SLSKD_DOWNLOADS_PATH" ]; then
  echo "note: SLSKD_DOWNLOADS_PATH ($SLSKD_DOWNLOADS_PATH) does not exist yet; start your slskd first" >&2
elif [ "$(stat -c %u "$SLSKD_DOWNLOADS_PATH" 2>/dev/null || echo "$PUID")" != "$PUID" ]; then
  echo "note: $SLSKD_DOWNLOADS_PATH is not owned by uid $PUID; run slskd with the same PUID/PGID as plsync" >&2
fi

echo "ok: folders ready for uid $PUID gid $PGID"
