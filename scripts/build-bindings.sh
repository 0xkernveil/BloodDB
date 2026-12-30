#!/bin/sh
# Stage exactly the product sources with the requested exports. The normal
# CLI manifest keeps its smaller capability set and contains no C imports.
set -eu
compiler=$1
target=$2
out=$PWD/build
mkdir -p "$out"
pkg=$(mktemp -d "$out/bindings.XXXXXX")
trap 'rm -rf "$pkg"' EXIT
mkdir "$pkg/src"
for file in src/*.blood; do
    case $file in
        *_tests.blood) continue ;;
        *) cp "$file" "$pkg/src/" ;;
    esac
done
cp package.lock "$pkg/"
cp bindings/blood/bridge.blood "$pkg/src/"
case "$target" in
    native)
        cp bindings/blood/session.blood "$pkg/src/embedded_session.blood"
        cp bindings/c/session.c "$pkg/session.c"
        ffi='Ffi {
        symbols: ["blooddb_exec", "blooddb_open", "blooddb_handle_exec", "blooddb_close",
                  "blooddb_session_main", "bdb_host_open", "bdb_host_exec", "bdb_host_close",
                  "bdb_host_send"]
        common: Link { c_sources: ["session.c"] }
    }' ;;
    memory)
        ffi='Ffi {
        symbols: ["blooddb_mem_exec", "bdb_size", "bdb_read", "bdb_write", "bdb_input", "bdb_output", "bdb_random"]
        common: Link { ld_flags: ["--allow-undefined"] }
    }' ;;
    *) exit 2 ;;
esac
cp "bindings/blood/$target.blood" "$pkg/src/embedded_$target.blood"
cat >"$pkg/package.blood" <<EOF
Package {
    name: "blooddb"
    src: "src"
    caps: [.Env, .Stdio, .Fs, .Random, .Clock]
    deps: [Dep { name: "parquet", source: .Blood }]
    ffi: $ffi
}
EOF
case "$compiler" in
    /*) ;;
    */*) compiler=$PWD/$compiler ;;
esac
cd "$pkg"
"$compiler" --db store check
if [ "$target" = native ]; then
    case "$(uname -s)" in
        Darwin) shared=libblooddb.dylib ;;
        Linux) shared=libblooddb.so ;;
        *) echo "Unsupported native library host" >&2; exit 1 ;;
    esac
    "$compiler" --db store build blooddb --emit cdylib --emit-header blooddb.h -o "$shared"
    "$compiler" --db store build blooddb --emit staticlib -o libblooddb.a
    # The static archive does not absorb the host session object. Keep the
    # public C ABI complete for both link modes.
    cc=${CC:-cc}
    "$cc" -std=c11 -c session.c -o session.o
    ar r libblooddb.a session.o
    mv "$shared" libblooddb.a blooddb.h "$out/"
else
    llvm=${LLVM_PREFIX:-}
    if [ "$(uname -s)" = Darwin ]; then
        llvm=${llvm:-/opt/homebrew/opt/llvm@22}
        if [ -z "${BLOOD_WASM_LD:-}" ] && [ -x /opt/homebrew/opt/lld@22/bin/wasm-ld ]; then
            export BLOOD_WASM_LD=/opt/homebrew/opt/lld@22/bin/wasm-ld
        fi
    fi
    if [ -n "$llvm" ] && [ -x "$llvm/bin/clang" ]; then
        CC=$llvm/bin/clang
        export CC BLOOD_CC=$CC PATH="$llvm/bin:$PATH"
    fi
    "$compiler" --db store build blooddb --target wasm32-unknown-unknown --emit cdylib -o blooddb.wasm
    mv blooddb.wasm "$out/"
fi
