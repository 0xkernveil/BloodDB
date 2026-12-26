#!/bin/sh
# Package a previously built native CLI and C bindings into a deterministic
# archive, then smoke-test the extracted blooddb binary. Does not invoke the
# Blood compiler or write into the source tree.
set -eu

usage() {
    echo "Usage: $0 VERSION TARGET [OUTDIR]" >&2
    echo "VERSION is a filename label such as v0.6.0 or dry-run." >&2
    echo "TARGET is linux-x86_64, linux-arm64 or darwin-arm64." >&2
    exit 2
}

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    usage
fi

version=$1
target=$2
outdir=${3:-dist}
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)

case "$version" in
    "" | "." | ".." | *..* | *[!A-Za-z0-9._-]*)
        echo "Invalid version label: $version" >&2
        exit 2
        ;;
esac

case "$target" in
    linux-x86_64)
        shared=libblooddb.so
        expected_os=Linux
        expected_arch=x86_64
        ;;
    linux-arm64)
        shared=libblooddb.so
        expected_os=Linux
        expected_arch="aarch64 arm64"
        ;;
    darwin-arm64)
        shared=libblooddb.dylib
        expected_os=Darwin
        expected_arch=arm64
        ;;
    *)
        echo "Unknown release target: $target" >&2
        exit 2
        ;;
esac

host_os=$(uname -s)
host_arch=$(uname -m)
if [ "$host_os" != "$expected_os" ]; then
    echo "Target $target requires $expected_os, host is $host_os" >&2
    exit 1
fi
arch_ok=0
for arch in $expected_arch; do
    if [ "$host_arch" = "$arch" ]; then
        arch_ok=1
        break
    fi
done
if [ "$arch_ok" -ne 1 ]; then
    echo "Target $target requires architecture $expected_arch, host is $host_arch" >&2
    exit 1
fi

need() {
    if [ ! -f "$1" ] || [ -L "$1" ]; then
        echo "Missing regular build output: $1" >&2
        exit 1
    fi
}

refuse_symlink_path() {
    path=$1
    current=""
    oldifs=$IFS
    IFS=/
    # Walk each prefix so a parent symlink cannot redirect later writes.
    set -- $path
    IFS=$oldifs
    if [ "${path#/}" != "$path" ]; then
        current=""
    else
        current=$(pwd)
    fi
    for part in "$@"; do
        [ -n "$part" ] || continue
        if [ -z "$current" ]; then
            current="/$part"
        else
            current="$current/$part"
        fi
        if [ -L "$current" ]; then
            echo "Refusing symlink path: $current" >&2
            exit 1
        fi
    done
}

publish_file() {
    src=$1
    dest=$2
    refuse_symlink_path "$dest"
    if [ -L "$dest" ]; then
        echo "Refusing to overwrite symlink: $dest" >&2
        exit 1
    fi
    mv "$src" "$dest"
}

need "$root/build/blooddb"
need "$root/build/blooddb.h"
need "$root/build/libblooddb.a"
need "$root/build/$shared"
need "$root/LICENSE"
need "$root/README.md"

if [ ! -x "$root/build/blooddb" ]; then
    echo "build/blooddb is not executable" >&2
    exit 1
fi

built_version=$("$root/build/blooddb" --version)
case "$version" in
    v[0-9]*.[0-9]*.[0-9]*)
        expected_version="blooddb ${version#v}"
        if [ "$built_version" != "$expected_version" ]; then
            echo "Binary version mismatch: expected $expected_version, got $built_version" >&2
            exit 1
        fi
        ;;
esac

if [ -L "$outdir" ]; then
    echo "Refusing symlink output directory: $outdir" >&2
    exit 1
fi
mkdir -p "$outdir"
refuse_symlink_path "$outdir"
outdir=$(CDPATH= cd -- "$outdir" && pwd)
refuse_symlink_path "$outdir"

archive_name="blooddb-${version}-${target}.tar.gz"
archive="$outdir/$archive_name"
checksum="$outdir/${archive_name}.sha256"
stage=$(mktemp -d "${TMPDIR:-/tmp}/blooddb-stage.XXXXXX")
unpack=$(mktemp -d "${TMPDIR:-/tmp}/blooddb-unpack.XXXXXX")
work=$(mktemp -d "${TMPDIR:-/tmp}/blooddb-work.XXXXXX")
cleanup() {
    rm -rf "$stage" "$unpack" "$work"
}
trap cleanup EXIT

prefix="blooddb-${version}-${target}"
mkdir "$stage/$prefix"
cp "$root/build/blooddb" "$stage/$prefix/blooddb"
cp "$root/build/blooddb.h" "$stage/$prefix/blooddb.h"
cp "$root/build/libblooddb.a" "$stage/$prefix/libblooddb.a"
cp "$root/build/$shared" "$stage/$prefix/$shared"
cp "$root/LICENSE" "$stage/$prefix/LICENSE"
cp "$root/README.md" "$stage/$prefix/README.md"
chmod 755 "$stage/$prefix/blooddb" "$stage/$prefix/$shared"
chmod 644 "$stage/$prefix/blooddb.h" "$stage/$prefix/libblooddb.a" \
    "$stage/$prefix/LICENSE" "$stage/$prefix/README.md"

python3 - "$stage" "$prefix" "$work/$archive_name" <<'PY'
import gzip
import io
import sys
import tarfile
from pathlib import Path

stage = Path(sys.argv[1])
prefix = sys.argv[2]
archive = Path(sys.argv[3])
root = stage / prefix
shared = next(path.name for path in root.iterdir() if path.name in {"libblooddb.so", "libblooddb.dylib"})
members = [
    (prefix, 0o755, True),
    (f"{prefix}/LICENSE", 0o644, False),
    (f"{prefix}/README.md", 0o644, False),
    (f"{prefix}/blooddb", 0o755, False),
    (f"{prefix}/blooddb.h", 0o644, False),
    (f"{prefix}/libblooddb.a", 0o644, False),
    (f"{prefix}/{shared}", 0o755, False),
]
members.sort(key=lambda item: item[0])

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
    for name, mode, is_dir in members:
        info = tarfile.TarInfo(name=name)
        info.mtime = 0
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        info.mode = mode
        path = stage / name
        if is_dir:
            info.type = tarfile.DIRTYPE
            info.name = name + "/"
            tar.addfile(info)
        else:
            data = path.read_bytes()
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

with archive.open("wb") as raw:
    with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        gz.write(buf.getvalue())
PY

echo "Archive contents:"
tar -tzf "$work/$archive_name"

python3 - "$work/$archive_name" "$prefix" "$shared" <<'PY'
import sys
import tarfile

archive, prefix, shared = sys.argv[1], sys.argv[2], sys.argv[3]
expected = {
    prefix,
    f"{prefix}/LICENSE",
    f"{prefix}/README.md",
    f"{prefix}/blooddb",
    f"{prefix}/blooddb.h",
    f"{prefix}/libblooddb.a",
    f"{prefix}/{shared}",
}
with tarfile.open(archive, "r:gz") as tar:
    names = set()
    for member in tar.getmembers():
        name = member.name.rstrip("/")
        if name.startswith("/") or ".." in name.split("/"):
            raise SystemExit(f"Unsafe archive member: {member.name}")
        names.add(name)
        lowered = name.lower()
        if lowered.endswith(".bdb") or "/build/" in f"/{name}/" or name.endswith("/blood"):
            raise SystemExit(f"Forbidden archive member: {member.name}")
    if names != expected:
        raise SystemExit(f"Unexpected archive members: {sorted(names)} != {sorted(expected)}")
PY

tar -xzf "$work/$archive_name" -C "$unpack"
bin="$unpack/$prefix/blooddb"
test -x "$bin"

echo "Smoke-test extracted binary:"
extracted_version=$("$bin" --version)
printf '%s\n' "$extracted_version"
if [ "$extracted_version" != "$built_version" ]; then
    echo "Extracted binary version mismatch: $extracted_version" >&2
    exit 1
fi
case "$version" in
    v[0-9]*.[0-9]*.[0-9]*)
        expected_version="blooddb ${version#v}"
        if [ "$extracted_version" != "$expected_version" ]; then
            echo "Extracted binary version mismatch: expected $expected_version, got $extracted_version" >&2
            exit 1
        fi
        ;;
esac
db="$unpack/smoke.bdb"
"$bin" init "$db"
"$bin" put "$db" smoke '{"ok":true}'
got=$("$bin" get "$db" smoke)
echo "get: $got"
"$bin" verify "$db"
case "$got" in
    *'"ok":true'* | *'"ok": true'*) ;;
    *)
        echo "Unexpected get output: $got" >&2
        exit 1
        ;;
esac

echo "Shared library dependencies:"
case "$host_os" in
    Linux) ldd "$bin" ;;
    Darwin) otool -L "$bin" ;;
esac

if command -v sha256sum >/dev/null 2>&1; then
    digest=$(sha256sum "$work/$archive_name" | awk '{print $1}')
    printf '%s  %s\n' "$digest" "$archive_name" >"$work/${archive_name}.sha256"
else
    digest=$(shasum -a 256 "$work/$archive_name" | awk '{print $1}')
    printf '%s  %s\n' "$digest" "$archive_name" >"$work/${archive_name}.sha256"
fi

publish_file "$work/$archive_name" "$archive"
publish_file "$work/${archive_name}.sha256" "$checksum"
echo "SHA-256 $digest  $archive_name"
echo "Wrote $archive"
