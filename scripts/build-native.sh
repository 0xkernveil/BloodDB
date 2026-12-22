#!/bin/sh
# Build the deliverable in a fresh Blood compiler store. On 0.0.19 a store
# populated by earlier source revisions can change the linked machine code.
set -eu
compiler=$1
name=$2
shift 2
case "$name" in
    blooddb|blooddb-asan|blooddb-ubsan) ;;
    *) echo "Unexpected output name" >&2; exit 2 ;;
esac
mkdir -p build
work=$(mktemp -d ./build/compile.XXXXXX)
trap 'rm -rf "$work"' EXIT
"$compiler" --db "$work/store" build "$@" -o "$work/$name"
mv -f "$work/$name" "build/$name"
