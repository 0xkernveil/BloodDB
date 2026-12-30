#!/bin/sh
# Install the pinned upstream toolchain only into this checkout.
# --print TARGET reports the release pins without downloading or running anything.
set -eu
cd "$(dirname "$0")/.."
version=0.0.28
commit=c3b7430d145ebedb7248e0b92a86780d14c8c211
base="https://github.com/anomalyco/blood/releases/download/v$version"
installer="https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh"
installer_sha=29e42b571c5a519500dd65a94a285d20ade25f9a953f78c935f139309b526251
manifest_sha=4aeba791cf32f29ca111e3b9774d04d0cbb91a7f79244fd4e271384c8a890150

if [ "$#" -eq 0 ]; then
    case "$(uname -sm)" in
        "Darwin arm64") target=macos-arm64 ;;
        "Linux x86_64") target=linux-x86_64 ;;
        "Linux aarch64") target=linux-arm64 ;;
        *) echo "No pinned Blood compiler for $(uname -sm)" >&2; exit 1 ;;
    esac
elif [ "$#" -eq 2 ] && [ "$1" = --print ]; then
    target=$2
else
    echo "Usage: $0 [--print macos-arm64|linux-x86_64|linux-arm64]" >&2
    exit 2
fi
# Archive digests are from v0.0.28/SHA256SUMS.txt. Compiler digests were
# measured separately on the 'blood' member of each verified archive.
case "$target" in
    macos-arm64)
        archive_sha=67037f4b13d6e8eacfd9f320dac2a02f9f6fe393263bed06d02ba281db2d9ee1
        binary_sha=b08e3888f5d24aa9f7974c3585361fc6866b51a3793bbb1fc89dbab342969eef ;;
    linux-x86_64)
        archive_sha=6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b
        binary_sha=988ce52183d0709b86602a9cc49d8a83282b25a636c196c384806868568cba10 ;;
    linux-arm64)
        archive_sha=657610f36a2c0b04148a651f2f1308f58ef304e11f2991a4b7e0ad2207db1bce
        binary_sha=352096ddb14ad462c8464e39ce1c2222098fda6a1f8b16ab679fafea10199853 ;;
    *) echo "Unknown release target: $target" >&2; exit 2 ;;
esac
file="blood-$version-$target.tar.gz"
if [ "$#" -gt 0 ]; then
    printf '%s  %s\n' "$installer_sha" "$installer" "$manifest_sha" "$base/SHA256SUMS.txt" \
        "$archive_sha" "$base/$file" "$binary_sha" toolchain/bin/blood
    exit 0
fi

check_sha() {
    if command -v sha256sum >/dev/null 2>&1; then
        printf '%s  %s\n' "$1" "$2" | sha256sum -c -
    else
        printf '%s  %s\n' "$1" "$2" | shasum -a 256 -c -
    fi
}

verified() {
    url=$1 name=$2 digest=$3
    if [ -L "$name" ]; then
        echo "Refusing symlinked download: $name" >&2
        exit 1
    fi
    if [ ! -f "$name" ]; then
        download=$(mktemp "./download.XXXXXX")
        trap 'rm -f "$download"' EXIT
        curl -q --proto '=https' --proto-redir '=https' -fLsS --retry 4 --retry-delay 2 \
            --connect-timeout 30 --max-time 600 -o "$download" "$url"
        check_sha "$digest" "$download"
        mv "$download" "$name"
        trap - EXIT
    fi
    check_sha "$digest" "$name"
}

mkdir -p "build/v$version"
cd "build/v$version"
verified "$installer" install-blood.sh "$installer_sha"
verified "$base/SHA256SUMS.txt" SHA256SUMS.txt "$manifest_sha"
grep -Fx "$archive_sha  $file" SHA256SUMS.txt >/dev/null || {
    echo "Release manifest disagrees with archive pin for $file" >&2
    exit 1
}
verified "$base/$file" "$file" "$archive_sha"
sh install-blood.sh --repo anomalyco/blood --root "$PWD/../toolchain" --version "$version" \
    --archive "$PWD/$file" --checksums "$PWD/SHA256SUMS.txt"
check_sha "$binary_sha" ../toolchain/bin/blood
../toolchain/bin/blood --version
