#!/bin/sh
# Installs Swarm from this checkout, or reinstalls it after a pull.
#
# `uv tool install` copies the code into uv's own environment, and the version number does
# not change between commits, so running it again after a pull keeps the old code. This
# script always reinstalls, rebuilding both the engine and the default set from this folder.
set -eu

cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
    echo "install.sh: uv is required; see https://docs.astral.sh/uv/" >&2
    exit 1
fi

uv tool install --reinstall ./defaults

echo
echo "Installed swarm from $(pwd) at $(git rev-parse --short HEAD 2>/dev/null || echo 'an unknown commit')."

# A running `swarm run` keeps the code it started with until it is restarted.
if running=$(ps -axo pid,command | grep -iE '^ *[0-9]+ [^ ]*python[^ ]* [^ ]*/swarm run( |$)'); then
    echo
    echo "A swarm run started before this install is still running the old code; restart it:"
    echo "$running"
fi

if ! command -v swarm >/dev/null 2>&1; then
    echo
    echo "swarm is not on your PATH yet: run \`uv tool update-shell\` and open a new terminal."
fi

echo
echo "First install: run \`swarm init\` to copy the included configuration, then fill in your models."
echo "Upgrade: \`swarm init --diff\` shows what this version's included configuration changes in your copy."
