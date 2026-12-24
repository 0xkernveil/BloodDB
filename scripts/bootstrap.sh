#!/bin/sh
# Install the pinned upstream toolchain only into this checkout.
# --print TARGET reports the release pins without downloading or running anything.
set -eu
cd "$(dirname "$0")/.."
version=0.0.22
commit=0d07ddcf89721ce27cff19f8a346029fc0f28937
base="https://github.com/anomalyco/blood/releases/download/v$version"
installer="https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh"
installer_sha=1ea6e84a721766502bac2cdcb22c96eb5157e161f321ef13d95f656d68ffc6cd
manifest_sha=2f390491c65fba7e82cec9e2d680a1e6ef62ddf54d19ce5fdf1f4ad56272b083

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
# Archive digests are from v0.0.22/SHA256SUMS.txt. Compiler digests were
# measured separately on the 'blood' member of each verified archive.
case "$target" in
    macos-arm64)
        archive_sha=c25990eff1787df0a1be04a66173f5f46c32d0c9c90766ec3b28a70d6f17d5c4
        binary_sha=ebe937efe9b4639d2767c8978a81a69ca41f9a3b7ffab14624a953df24d551c4 ;;
    linux-x86_64)
        archive_sha=f2189452575967f00d754e8a9c67dc6a915f9d8e8110b65514dcf52547e20b7b
        binary_sha=00ef5d447d5caaf6ee633e00cf645aeb4904c7fd9f0e381145721d99067bfc88 ;;
    linux-arm64)
        archive_sha=2a40114ff137097ea3910351f8859762712af567d5d4387ccf92ed15071da468
        binary_sha=48eceb493da93ef4e7f7da98d719229f9f99392cf71f19b779f6cab2501159de ;;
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
