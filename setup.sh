#!/bin/sh
# Set the tray up: backend, autostart and the start-server default.
#
# Plain POSIX sh, so it runs the same from bash, zsh, fish or dash. It is only
# a convenience wrapper - setup.py needs no virtualenv and no dependencies, so
# `python3 setup.py` does exactly the same thing.
set -eu

dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

exec python3 "$dir/setup.py" "$@"
