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

if ! command -v npm >/dev/null 2>&1; then
    echo "install.sh: npm is required to build the web UI; install Node.js 22.19+" >&2
    exit 1
fi

if ! node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 19) ? 0 : 1)' 2>/dev/null; then
    echo "install.sh: Node.js 22.19+ is required to build the web UI; found $(node --version 2>/dev/null || echo 'no node')" >&2
    exit 1
fi

# The web UI is a static export that the wheel ships, so it is built before the install.
(cd web && npm ci && npm run build)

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
