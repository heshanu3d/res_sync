#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
mkdir -p build
stage=$(mktemp -d "${TMPDIR:-/tmp}/ressync-linux-package.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT HUP INT TERM
app="$stage/ressync-client-linux-amd64"
mkdir -p "$app/bin" "$app/ui"
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o "$app/bin/ressync-core" ./cmd/ressync-core
cp ui/*.py "$app/ui/"
cp -R ui/assets "$app/ui/"
cp requirements.txt versions.yaml start-client.sh install-client-deps.sh CLIENT-LINUX.md "$app/"
tar -C "$stage" -czf build/client-linux-amd64.tar.gz ressync-client-linux-amd64
printf '%s\n' '产物：build/client-linux-amd64.tar.gz'
