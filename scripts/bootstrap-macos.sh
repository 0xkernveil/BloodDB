#!/bin/sh
# Backward-compatible entry point for the original macOS instructions.
set -eu
test "$(uname -sm)" = "Darwin arm64" || { echo "Use scripts/bootstrap.sh on Linux" >&2; exit 1; }
exec sh "$(dirname "$0")/bootstrap.sh" "$@"
