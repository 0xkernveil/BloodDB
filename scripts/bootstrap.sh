#!/bin/sh
# Install the pinned upstream toolchain only into this checkout.
# --print TARGET reports the release pins without downloading or running anything.
set -eu
cd "$(dirname "$0")/.."
version=0.0.23
commit=f3fc22cb0beab5bef698feaf274a7d472deb61af
base="https://github.com/anomalyco/blood/releases/download/v$version"
installer="https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh"
installer_sha=efcfc001edd1fe2ca77705a0efbed7b780ce7efc7516ed6d64ec13699e1c6fc3
manifest_sha=94ebc7de3960f5c4b0279d58216e9520788a4a682a566a12838d08e8ea55ffbb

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
# Archive digests are from v0.0.23/SHA256SUMS.txt. Compiler digests were
# measured separately on the 'blood' member of each verified archive.
case "$target" in
    macos-arm64)
        archive_sha=f211878a859e2c230a952092a10b07979783afc18d68ab321f4ea927c3e34355
        binary_sha=afa1d66753c45e036ff0764befcddab2395ea34f7819cd72b9e70ff7fcab03e3 ;;
    linux-x86_64)
        archive_sha=22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a
        binary_sha=94a976eface5c6d2aa6e47ecc67791e0efbd041c6cc01b56c430428855e3d654 ;;
    linux-arm64)
        archive_sha=d91624e00ac7560d213b17b6e0e44bd147710971a15a4fbd6985bf6efb506d7e
        binary_sha=58787b4af1d1a2a8b778aaa78e596a35dfcaf8ba29c133a1e56e534521871297 ;;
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
