#!/bin/sh
set -eu
out=$PWD/build
scratch=$(mktemp -d "$out/test-ffi.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
cc=${CC:-cc}
set --
if [ "$(uname -s)" = Linux ]; then
    # Keep system libraries after the archive for single-pass ELF linkers.
    set -- -pthread -ldl -lm
fi
"$cc" -std=c11 -Ibuild -Wall -Wextra -Werror tests/embedded.c -Lbuild -lblooddb "$@" \
    -Wl,-rpath,"$out" -o "$scratch/client-dynamic"
"$cc" -std=c11 -Ibuild -Wall -Wextra -Werror tests/embedded.c build/libblooddb.a "$@" -o "$scratch/client-static"
for kind in dynamic static; do
    mkdir "$scratch/$kind"
    (
        cd "$scratch/$kind"
        PATH=/usr/bin:/bin "../client-$kind"
        "$out/blooddb" verify ffi.bdb
    )
done
cmp "$scratch/dynamic/ffi.bdb" "$scratch/static/ffi.bdb" >/dev/null 2>&1 && {
    echo 'Unexpectedly identical UUIDs' >&2
    exit 1
}
PYTHONPATH=bindings/python "${PYTHON:-python3}" tests/ffi_smoke.py
