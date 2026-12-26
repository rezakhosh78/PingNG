#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source_url="https://github.com/2dust/AndroidLibXrayLite.git"
source_commit="00e805b705cbdb1bd935450e62bdf56558241e3c"
xray_module="github.com/patterniha/xray-core"
xray_version="v0.0.0-20261222204406-9af0f0cd3a00"
xray_commit="9af0f0cd3a00fc0347746b5e0a0f3e4282d27cc8"
gomobile_version="v0.0.0-20261011034528-197770444867"
ndk_version="29.0.14206865"
minimum_go_version="1.27.3"

: "${ANDROID_HOME:=${ANDROID_SDK_ROOT:-}}"
: "${ANDROID_SDK_ROOT:=$ANDROID_HOME}"
: "${ANDROID_NDK_HOME:=${ANDROID_NDK_ROOT:-$ANDROID_HOME/ndk/$ndk_version}}"
: "${ANDROID_NDK_ROOT:=$ANDROID_NDK_HOME}"
export ANDROID_HOME ANDROID_SDK_ROOT ANDROID_NDK_HOME ANDROID_NDK_ROOT

command -v git >/dev/null || { echo "git is required" >&2; exit 1; }
command -v go >/dev/null || { echo "Go $minimum_go_version or newer is required" >&2; exit 1; }
command -v gomobile >/dev/null || { echo "Install gomobile@$gomobile_version first" >&2; exit 1; }
command -v unzip >/dev/null || { echo "unzip is required" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
[[ -d "$ANDROID_NDK_HOME" ]] || { echo "Android NDK $ndk_version not found at $ANDROID_NDK_HOME" >&2; exit 1; }

go_version="$(go env GOVERSION | sed 's/^go//')"
if [[ "$(printf '%s\n%s\n' "$minimum_go_version" "$go_version" | sort -V | head -n1)" != "$minimum_go_version" ]]; then
    echo "Go $minimum_go_version or newer is required; found $go_version" >&2
    exit 1
fi

aar_path="$project_dir/app/libs/libv2ray.aar"
[[ -s "$aar_path" ]] || { echo "Bundled libv2ray.aar is required to retain the pinned geo assets" >&2; exit 1; }

work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
source_dir="$work_dir/AndroidLibXrayLite"
git clone --filter=blob:none --no-checkout "$source_url" "$source_dir"
git -C "$source_dir" fetch --depth 1 origin "$source_commit"
git -C "$source_dir" checkout --detach "$source_commit"

# Retain the wrapper's fork-specific API, but use the compatible Xray fork
# commit that includes upstream Xray-core v26.12.22.
cd "$source_dir"
go mod edit -replace="github.com/xtls/xray-core=$xray_module@$xray_version"
go mod tidy -v

resolved_xray="$(go list -m -f '{{.Replace.Version}}' github.com/xtls/xray-core)"
[[ "$resolved_xray" == "$xray_version" ]] || {
    echo "Wrong Xray module selected: expected $xray_version, got $resolved_xray" >&2
    exit 1
}
echo "Building Xray core fork commit $xray_commit ($resolved_xray)"
xray_module_dir="$(go list -m -f '{{.Dir}}' github.com/xtls/xray-core)"
version_file="$xray_module_dir/common/version/version.go"
[[ -s "$version_file" ]] || { echo "Cannot verify Xray version: $version_file is missing" >&2; exit 1; }
for field in Major:26 Minor:12 Patch:22; do
    grep -Eq "^[[:space:]]*${field%:*}[[:space:]]+byte[[:space:]]*=[[:space:]]*${field#*:}[[:space:]]*$" "$version_file" || {
    echo "Pinned Xray source does not declare v26.12.22 in common/version/version.go" >&2
    exit 1
    }
done
echo "Verified Xray-core v26.12.22 from $version_file"

mkdir -p "$source_dir/assets"
unzip -jo "$aar_path" 'assets/*' -d "$source_dir/assets" >/dev/null

gomobile init
gomobile bind -v -androidapi 24 -trimpath -ldflags='-s -w -buildid= -checklinkname=0' -o "$work_dir/libv2ray-api24.aar" ./

python3 - "$work_dir/libv2ray-api24.aar" <<'PY'
import re
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as aar:
    names = set(aar.namelist())
    manifest = aar.read("AndroidManifest.xml").decode("utf-8")
    if not re.search(r'android:minSdkVersion\s*=\s*["\']24["\']', manifest):
        raise SystemExit("The generated Xray AAR does not declare minSdkVersion 24")
    if "classes.jar" not in names:
        raise SystemExit("The generated Xray AAR is missing classes.jar")
    for abi in ("arm64-v8a", "armeabi-v7a", "x86", "x86_64"):
        if f"jni/{abi}/libgojni.so" not in names:
            raise SystemExit(f"The generated Xray AAR is missing {abi}/libgojni.so")
PY

install -m 0644 "$work_dir/libv2ray-api24.aar" "$aar_path"
aar_sha256="$(sha256sum "$aar_path" | awk '{print $1}')"
marker_dir="$project_dir/app/src/main/assets"
mkdir -p "$marker_dir"
printf 'Xray-core=%s\nCommit=%s\nAAR-SHA256=%s\n' "v26.12.22" "$xray_commit" "$aar_sha256" > "$marker_dir/xray-core-build-info.txt"
echo "Updated AAR SHA-256: $aar_sha256"
echo "Wrote build-verified runtime marker: $marker_dir/xray-core-build-info.txt"
