#!/bin/sh
# Install the pinned upstream toolchain only into this checkout.
# --print TARGET reports the release pins without downloading or running anything.
set -eu
cd "$(dirname "$0")/.."
version=0.0.25
commit=427981f4d5a53da52eaa1f70b75170bd23c2de46
base="https://github.com/anomalyco/blood/releases/download/v$version"
installer="https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh"
installer_sha=274a4dcb8b763c0f565110f77aa764f26b1d46dd071cbed569ecf195ede8adb3
manifest_sha=d7dd09e1e62810dd0f5e1f4718a248fb5ba74f5f84a6119ba427ac52635c12f9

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
# Archive digests are from v0.0.25/SHA256SUMS.txt. Compiler digests were
# measured separately on the 'blood' member of each verified archive.
case "$target" in
    macos-arm64)
        archive_sha=d480f13c805a11a829297fd5dcc9cb0cef71fbcbbacae87725dd3edaabdbe566
        binary_sha=50913458f1b8177e8a094bb49efec55f5c7d13c6fedd06feef828207a2eba1c6 ;;
    linux-x86_64)
        archive_sha=0c5e90877eda2a174500dbe02f37b35b0c5e771a7e60919b3eb42cb517fd7e84
        binary_sha=1b4f8035447afe307ce1c48239579948ddab8b0014e09f44661e7eafd63192de ;;
    linux-arm64)
        archive_sha=68a0dd09f4386ee8a39c4120857e015fc94afa1830ca98341bb7a0fb294b2249
        binary_sha=aaa7315603a5396171a94babf95bfb3b499df3a542764e7154ce1366ef841580 ;;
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
