#!/bin/sh
# Install only in this checkout. Digests pinned during G1, including the installer.
set -eu
cd "$(dirname "$0")/.."
test "$(uname -sm)" = "Darwin arm64" || { echo "Requires macOS arm64" >&2; exit 1; }
version=0.0.19
commit=2d107f137191b2c89b36998034017627a48fbf34
file="blood-$version-macos-arm64.tar.gz"
base="https://github.com/anomalyco/blood/releases/download/v$version"
mkdir -p build
cd build
verified() {
    url=$1 name=$2 digest=$3
    if ! test -f "$name"; then
        local_tmp=$(mktemp "./download.XXXXXX")
        trap 'rm -f "$local_tmp"' EXIT
        curl -q --proto '=https' -fLsS --retry 2 -o "$local_tmp" "$url"
        echo "$digest  $local_tmp" | shasum -a 256 -c -
        mv "$local_tmp" "$name"
        trap - EXIT
    fi
    echo "$digest  $name" | shasum -a 256 -c -
}
verified "https://raw.githubusercontent.com/anomalyco/blood/$commit/tools/install/install.sh" install-blood.sh \
    2e2c0e901fda87443130bc45e69678974c581a466e645b441b3dc0d0dfe44ab8
verified "$base/SHA256SUMS.txt" SHA256SUMS.txt \
    4239c925e789e1dfeb44410f66206391fb010a5b4da4722b37b9037a80002ae2
verified "$base/$file" "$file" \
    7cbb55dae59d7224e2d1fb1c6a204a4d360105c258f7a8a0e463637ced922128
sh install-blood.sh --repo anomalyco/blood --root "$PWD/toolchain" --version "$version" \
    --archive "$PWD/$file" --checksums "$PWD/SHA256SUMS.txt"
echo '32d3a8daea9302f9bef714a485a422583c6639af40398ab4aebd96c79e736ca8  toolchain/bin/blood' | shasum -a 256 -c -
toolchain/bin/blood --version
