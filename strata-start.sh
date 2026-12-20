#!/usr/bin/env bash
# Start the Strata server for the tray, with the most recently used model.
#
# The counterpart of llama-start.sh. The tray itself can also start the
# server through Strata's own tools (tracked, drains cleanly on stop); this
# script is the fallback for a tray with no Strata checkout reachable, and a
# way to start the server by hand the same way the tray would.
#
# Plain bash; logs to $XDG_STATE_HOME/strata/server.log (default
# ~/.local/state/strata/server.log). The server binds 127.0.0.1 unless the
# run config says otherwise.
set -eu

# The panel's lookup: STRATA_SOURCE, the AI home and earlier homes, ~/dev/Strata.
SRC=$(python3 "$(dirname -- "$(readlink -f -- "$0")")/preferences.py" strata-source)
ROOT="$SRC/terminal"

if [ ! -d "$ROOT" ]; then
    echo "strata-start: no Strata checkout at $SRC (set STRATA_SOURCE)" >&2
    exit 1
fi

# Strata's own virtualenv when there is one, else whatever python3 is here.
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
    PY="$(command -v python3)"
fi

# The most recently used run config (setup's start marks it by touching it).
CFG=$(ls -t "$ROOT"/strata-*.json 2>/dev/null | grep -v 'shared-settings' | head -n 1 || true)
if [ -z "$CFG" ]; then
    echo "strata-start: no model is installed in $ROOT - install one first" >&2
    exit 1
fi

PORT="${STRATA_PORT:-${LLAMA_ARG_PORT:-8080}}"
LOG_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/strata"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/server.log"

{
    echo ""
    echo "=== tray start $(date '+%F %T') ==="
} >> "$LOG"

cd "$ROOT"
nohup "$PY" serve/server.py --engine strata --config "$CFG" --port "$PORT" \
    >> "$LOG" 2>&1 &

echo "Strata server starting: $(basename "$CFG") on http://127.0.0.1:$PORT (log: $LOG)"
