#!/bin/sh
# Install the pinned upstream toolchain only into this checkout.
# --print TARGET reports the release pins without downloading or running anything.
set -eu
cd "$(dirname "$0")/.."
version=0.0.19
commit=2d107f137191b2c89b36998034017627a48fbf34
base="https://github.com/anomalyco/blood/releases/download/v$version"
installer="https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh"
installer_sha=2e2c0e901fda87443130bc45e69678974c581a466e645b441b3dc0d0dfe44ab8
manifest_sha=4239c925e789e1dfeb44410f66206391fb010a5b4da4722b37b9037a80002ae2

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
# Archive digests are from v0.0.19/SHA256SUMS.txt. Compiler digests were
# measured separately on the 'blood' member of each verified archive.
case "$target" in
    macos-arm64)
        archive_sha=7cbb55dae59d7224e2d1fb1c6a204a4d360105c258f7a8a0e463637ced922128
        binary_sha=32d3a8daea9302f9bef714a485a422583c6639af40398ab4aebd96c79e736ca8 ;;
    linux-x86_64)
        archive_sha=1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8
        binary_sha=64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d ;;
    linux-arm64)
        archive_sha=248d179c4d42c238a05ab8508b5de2c9ee32782290532274e8056393e46d1e90
        binary_sha=a79d39d8e32d9dfbc468d52d7388bb966f80d8472236ef014f8c5065500380c7 ;;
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
        curl -q --proto '=https' --proto-redir '=https' -fLsS --retry 2 \
            --connect-timeout 30 --max-time 600 -o "$download" "$url"
        check_sha "$digest" "$download"
        mv "$download" "$name"
        trap - EXIT
    fi
    check_sha "$digest" "$name"
}

mkdir -p build
cd build
verified "$installer" install-blood.sh "$installer_sha"
verified "$base/SHA256SUMS.txt" SHA256SUMS.txt "$manifest_sha"
grep -Fx "$archive_sha  $file" SHA256SUMS.txt >/dev/null || {
    echo "Release manifest disagrees with archive pin for $file" >&2
    exit 1
}
verified "$base/$file" "$file" "$archive_sha"
sh install-blood.sh --repo anomalyco/blood --root "$PWD/toolchain" --version "$version" \
    --archive "$PWD/$file" --checksums "$PWD/SHA256SUMS.txt"
check_sha "$binary_sha" toolchain/bin/blood
toolchain/bin/blood --version
