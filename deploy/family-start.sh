#!/usr/bin/env bash
# ExecStart for family.service on edge. Every (re)start is a deploy:
# fast-forward to origin/main, sync the venv, migrate the database, then exec
# gunicorn. The prep steps fail open: a GitHub or PyPI outage, or a bad push,
# logs a warning and the last code on disk still serves. Recovery from a
# broken deploy is therefore "push a fix, then systemctl restart family".
#
# This file lives in the repo and is replaced by the git reset below while it
# is running. Bash would keep reading the old copy, so after updating the
# script re-executes itself; the steps after that always match the code.
#
# Same pattern as bowl_pool/deploy/bowl_pool-start.sh, plus the re-exec.

APP=/var/family/app
VENV=/var/family/venv
LOG=/var/family/log/deploy.log
STAMP=/var/family/.requirements-hash

log() { echo "$(date -Is) $*" | tee -a "$LOG" >&2; }

cd "$APP" || exit 1
mkdir -p "$(dirname "$LOG")"

if [[ -z "${FAMILY_START_UPDATED:-}" ]]; then
    if git fetch --quiet origin && git reset --quiet --hard origin/main; then
        log "checked out $(git rev-parse HEAD)"
    else
        log "WARNING: git update failed; starting with $(git rev-parse HEAD 2>/dev/null || echo unknown)"
    fi
    export FAMILY_START_UPDATED=1
    exec /bin/bash "$APP/deploy/family-start.sh"
fi

NEW=$(sha256sum requirements.txt | cut -d' ' -f1)
if [[ "$NEW" != "$(cat "$STAMP" 2>/dev/null)" ]]; then
    if "$VENV/bin/pip" install -q -r requirements.txt; then
        echo "$NEW" > "$STAMP"
        log "requirements installed"
    else
        log "WARNING: pip install failed; continuing with existing venv"
    fi
fi

export DATABASE_PATH="${DATABASE_PATH:-/var/family/data/family.db}"
"$VENV/bin/flask" --app wsgi db upgrade 2>>"$LOG" \
    || log "WARNING: database migration failed; see $LOG"

GIT_SHA=$(git rev-parse HEAD 2>/dev/null || echo unknown)
export GIT_SHA
log "starting gunicorn at $GIT_SHA"
# Lets one worker run the bowl score updater; see family/bowl/service.py.
export FAMILY_BACKGROUND_JOBS=1
exec "$VENV/bin/gunicorn" wsgi:app --bind 127.0.0.1:8882 --workers 2
