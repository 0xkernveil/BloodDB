#!/bin/sh
# Install only in this checkout. Digests pinned during G1, including the installer.
set -eu
cd "$(dirname "$0")/.."
version=0.0.19
commit=2d107f137191b2c89b36998034017627a48fbf34
case "$(uname -sm)" in
    "Darwin arm64")
        platform=macos-arm64
        archive_digest=7cbb55dae59d7224e2d1fb1c6a204a4d360105c258f7a8a0e463637ced922128
        compiler_digest=32d3a8daea9302f9bef714a485a422583c6639af40398ab4aebd96c79e736ca8
        ;;
    "Linux x86_64")
        platform=linux-x86_64
        archive_digest=1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8
        compiler_digest=64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d
        ;;
    *) echo "Requires macOS arm64 or Linux x86-64" >&2; exit 1 ;;
esac
# macOS ships shasum. Linux distributions always have sha256sum but not always shasum.
if command -v shasum >/dev/null 2>&1; then
    sha256() { shasum -a 256 "$@"; }
else
    sha256() { sha256sum "$@"; }
fi
file="blood-$version-$platform.tar.gz"
base="https://github.com/anomalyco/blood/releases/download/v$version"
mkdir -p build
cd build
verified() {
    url=$1 name=$2 digest=$3
    if ! test -f "$name"; then
        local_tmp=$(mktemp "./download.XXXXXX")
        trap 'rm -f "$local_tmp"' EXIT
        curl -q --proto '=https' -fLsS --retry 2 -o "$local_tmp" "$url"
        echo "$digest  $local_tmp" | sha256 -c -
        mv "$local_tmp" "$name"
        trap - EXIT
    fi
    echo "$digest  $name" | sha256 -c -
}
verified "https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh" install-blood.sh \
    2e2c0e901fda87443130bc45e69678974c581a466e645b441b3dc0d0dfe44ab8
verified "$base/SHA256SUMS.txt" SHA256SUMS.txt \
    4239c925e789e1dfeb44410f66206391fb010a5b4da4722b37b9037a80002ae2
verified "$base/$file" "$file" "$archive_digest"
sh install-blood.sh --repo anomalyco/blood --root "$PWD/toolchain" --version "$version" \
    --archive "$PWD/$file" --checksums "$PWD/SHA256SUMS.txt"
echo "$compiler_digest  toolchain/bin/blood" | sha256 -c -
toolchain/bin/blood --version
