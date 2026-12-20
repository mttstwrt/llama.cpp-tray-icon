#!/bin/sh
# Start the llama.cpp router and its tray icon.
#
# Plain POSIX sh, so it runs the same from bash, zsh, fish or dash. It is only
# a convenience wrapper: llama_tray.py creates its own virtualenv, starts the
# router and writes the logs, so `python3 llama_tray.py --start` does exactly
# the same thing.
set -eu

dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# The router listens on 127.0.0.1 unless LLAMA_ARG_HOST says otherwise, for
# example LLAMA_ARG_HOST=0.0.0.0 in ~/.config/environment.d/ so other machines
# can reach it. NOTE: with no --api-key and the default CORS '*', anything that
# can reach the port can drive the router and any MCP tools it was started
# with, so limit the port with a firewall. The tray talks to it over 127.0.0.1.
LLAMA_ARG_HOST=${LLAMA_ARG_HOST:-127.0.0.1}; export LLAMA_ARG_HOST
LLAMA_ARG_PORT=${LLAMA_ARG_PORT:-8080}; export LLAMA_ARG_PORT

exec python3 "$dir/llama_tray.py" --start "$@"
