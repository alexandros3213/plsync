#!/usr/bin/env bash
# Deploy this checkout to the machine that runs plsync (e.g. a Raspberry Pi).
#
#   cp scripts/deploy.env.example deploy.env    # then fill it in (deploy.env is not committed)
#   sh scripts/deploy.sh             # deploy
#   sh scripts/deploy.sh --check     # only look for changes made on the server, deploy nothing
#   sh scripts/deploy.sh --force     # deploy even over files changed on the server
#   sh scripts/deploy.sh --test      # run the test suite locally first
#
# Steps: 1. look for files changed on the server since the last deploy (they would be
# overwritten), 2. back up the database and the current code on the server, 3. stop a
# running sync after its current song and wait, 4. copy the code, 5. rebuild and start,
# 6. wait until /health answers. Works from Linux, macOS and Git Bash on Windows.
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f deploy.env ] || { echo "deploy.env is missing: cp scripts/deploy.env.example deploy.env and fill it in" >&2; exit 2; }
# shellcheck disable=SC1091
. ./deploy.env
: "${DEPLOY_HOST:?set DEPLOY_HOST in deploy.env (user@host)}"
: "${DEPLOY_PATH:?set DEPLOY_PATH in deploy.env (the folder with docker-compose.yml on the server)}"
DEPLOY_BACKUPS="${DEPLOY_BACKUPS:-~/plsync-backups}"

CHECK_ONLY=0 FORCE=0 RUN_TESTS=0
for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    --force) FORCE=1 ;;
    --test) RUN_TESTS=1 ;;
    *) echo "unknown option $arg" >&2; exit 2 ;;
  esac
done

remote() { ssh -o BatchMode=yes "$DEPLOY_HOST" "cd '$DEPLOY_PATH' && $1"; }

echo "== 1. changes made on the server since the last deploy"
# .deploy-manifest (written at the end of every deploy) lists "sha256  path" of every deployed file.
drift=$(remote 'if [ -f .deploy-manifest ]; then sha256sum --quiet -c .deploy-manifest 2>/dev/null | sed "s/: FAILED.*//" || true; else echo "__NO_MANIFEST__"; fi')
new_files=$(remote 'if [ -f .deploy-manifest ]; then find plsync scripts tests browser-scraper -type f ! -path "*/__pycache__/*" 2>/dev/null | sort > /tmp/plsync-now.txt; cut -c67- .deploy-manifest | sort > /tmp/plsync-was.txt; comm -23 /tmp/plsync-now.txt /tmp/plsync-was.txt; fi')
if [ "$drift" = "__NO_MANIFEST__" ]; then
  echo "   no manifest yet (first deploy with this script): cannot check; continuing"
elif [ -n "$drift$new_files" ]; then
  echo "   These files differ from the last deploy (edited on the server?):"
  printf '%s\n' "$drift" "$new_files" | sed '/^$/d; s/^/     /'
  if [ "$FORCE" -ne 1 ]; then
    echo "   Copy the changes into this checkout first, or run with --force to overwrite them." >&2
    exit 1
  fi
  echo "   --force: they will be overwritten (the code backup in step 2 keeps them)"
else
  echo "   none"
fi
[ "$CHECK_ONLY" -eq 1 ] && exit 0

if [ "$RUN_TESTS" -eq 1 ]; then
  echo "== tests"
  python -m pytest -q
fi

echo "== 2. package"
stage="$(mktemp -d -t plsync-deploy.XXXXXX)"
pkg="$stage.tgz"
tar --exclude=./data --exclude=./secrets --exclude=./.env --exclude=./deploy.env --exclude=./.versions \
    --exclude=./.claude --exclude=./assets --exclude=./private --exclude='__pycache__' --exclude=./.pytest_cache \
    --exclude=./tests/fixtures/live --exclude='*.7z' --exclude=./.git --exclude=./graphify-out \
    --exclude=./CLAUDE.md --exclude=./.graphifyignore --exclude=./clients --exclude=./.venv --exclude=./venv \
    --exclude=./.ruff_cache --exclude=./.mypy_cache -cf - . | tar -xf - -C "$stage"
# LF line endings, as in the repository (.gitattributes), even from a Windows checkout.
# Perl decides what is text (-T) and rewrites bytes as they are (grep can't: on Windows
# it hides the CRs, and its flags differ on macOS).
find "$stage" -type f -print0 | xargs -0 perl -e 'for my $f (@ARGV) {
  next unless -T $f; open(my $in, "<:raw", $f) or next; my $s = do { local $/; <$in> }; close $in;
  next unless defined $s && $s =~ s/\r\n/\n/g; open(my $out, ">:raw", $f) or die "$f: $!"; print $out $s; close $out }'
tar -czf "$pkg" -C "$stage" .
rm -rf "$stage"
echo "   $(tar -tzf "$pkg" | grep -cv '/$') files"
scp -o BatchMode=yes -q "$pkg" "$DEPLOY_HOST:/tmp/plsync-deploy.tgz"
rm -f "$pkg"

echo "== 3. back up the database and the current code on the server"
remote "mkdir -p $DEPLOY_BACKUPS && TS=\$(date +%Y%m%d-%H%M%S) \
  && docker compose exec -T worker python -c \"import sqlite3; s=sqlite3.connect('/data/state.db'); d=sqlite3.connect('/data/state.db.bak'); s.backup(d); d.close()\" \
  && cp data/worker/state.db.bak $DEPLOY_BACKUPS/state.db.\$TS \
  && tar --exclude=./data --exclude=./secrets --exclude=./.env -czf $DEPLOY_BACKUPS/code.\$TS.tgz . \
  && echo \"   $DEPLOY_BACKUPS/state.db.\$TS and code.\$TS.tgz\""

echo "== 4. stop a running sync after its current song"
remote 'docker compose exec -T worker python -c "
import json, os, time, urllib.request
req = lambda path, method=\"GET\": urllib.request.urlopen(urllib.request.Request(\"http://127.0.0.1:8080\" + path, method=method,
    headers={\"Authorization\": \"Bearer \" + os.environ[\"WEB_AUTH_TOKEN\"]}), timeout=10)
if json.load(req(\"/health\"))[\"sync_running\"]:
    req(\"/sync/cancel\", \"POST\")
    print(\"   waiting for the current song to finish\", flush=True)
    for _ in range(600):
        time.sleep(1)
        if not json.load(req(\"/health\"))[\"sync_running\"]:
            break
print(\"   no sync running\")
"'

echo "== 5. copy, rebuild, start"
remote 'tar -xzf /tmp/plsync-deploy.tgz -C . && rm /tmp/plsync-deploy.tgz \
  && find plsync scripts tests browser-scraper -type f ! -path "*/__pycache__/*" -print0 2>/dev/null | sort -z | xargs -0 sha256sum > .deploy-manifest \
  && docker compose up -d --build 2>&1 | tail -4'

echo "== 6. health"
remote 'for i in $(seq 1 30); do sleep 3; s=$(docker compose ps --format "{{.Name}} {{.Status}}" worker); case "$s" in *healthy*) echo "   $s"; break;; esac; done; grep __version__ plsync/__init__.py'
echo "done"
