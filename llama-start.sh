#!/bin/sh
# Start the llama.cpp router and its tray icon.
#
# Plain POSIX sh, so it runs the same from bash, zsh, fish or dash. It is only
# a convenience wrapper: llama_tray.py creates its own virtualenv, starts the
# router and writes the logs, so `python3 llama_tray.py --start` does exactly
# the same thing.
set -eu

dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# Bind the router to every interface, so the homelab server's Odysseus can
# reach it over the LAN; the tray itself still talks to it over 127.0.0.1.
# Set explicitly rather than inherited, so it doesn't depend on
# ~/.config/environment.d. NOTE: with no --api-key and the default CORS '*',
# anything that can reach port 8080 here can drive the router and any MCP
# tools it was started with — keep ufw limiting 8080 to the server. Set it
# back to 127.0.0.1 for loopback only.
LLAMA_ARG_HOST=0.0.0.0; export LLAMA_ARG_HOST
LLAMA_ARG_PORT=8080; export LLAMA_ARG_PORT

exec python3 "$dir/llama_tray.py" --start "$@"
