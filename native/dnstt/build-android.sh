#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to NDK r28c}"
out=${1:?Supply an absolute staging directory}
[[ "$out" == /* ]]
bin="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin"
export GOTOOLCHAIN=local
sha256sum --quiet -c SOURCE.sha256
go mod verify
for row in arm64-v8a:arm64:aarch64-linux-android armeabi-v7a:arm:armv7a-linux-androideabi x86_64:amd64:x86_64-linux-android x86:386:i686-linux-android; do
  IFS=: read -r abi arch triple <<< "$row"
  mkdir -p "$out/$abi"
  echo "Building $abi"
  CC="$bin/${triple}24-clang" GOOS=android GOARCH="$arch" CGO_ENABLED=1 \
    go build -mod=readonly -buildvcs=false -trimpath -o "$out/$abi/libdnstt.so" ./dnstt-client
  sha256sum "$out/$abi/libdnstt.so"
done
