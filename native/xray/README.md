# AndroidLibXrayLite for Android 7+

PingNG bundles AndroidLibXrayLite with fork-specific Xray changes, including
ServerLess v57 FinalMask `merge` support. The AAR is built for Android API 24
and is intended for Android 7 and newer.

## Xray-core update

The target core is **Xray v26.12.22**. The compatible `patterniha/xray-core`
fork commit is pinned to:

`9af0f0cd3a00fc0347746b5e0a0f3e4282d27cc8`

This fork commit merges upstream XTLS/Xray-core through `cb0b20ee`
(v26.12.22) while retaining the fork's local changes. Do not replace it with
the plain upstream binary or module: that would drop PingNG's fork-specific
FinalMask functionality.

The AndroidLibXrayLite wrapper source remains pinned to commit
`00e805b705cbdb1bd935450e62bdf56558241e3c`; the build script applies the
Xray-core fork override locally before resolving Go modules.

## Rebuild the AAR

Requirements: Go 1.27.3 or newer, JDK, Android SDK, Android NDK
`29.0.14206865`, `git`, `unzip`, and the pinned gomobile version.

```sh
go install golang.org/x/mobile/cmd/gomobile@v0.0.0-20261011034528-197770444867
export PATH="$(go env GOPATH)/bin:$PATH"
export ANDROID_HOME="$HOME/Android/Sdk"
export ANDROID_NDK_HOME="$ANDROID_HOME/ndk/29.0.14206865"
native/xray/build-android.sh
```

The script:
1. Checks the Go and Android NDK toolchain.
2. Checks out the pinned AndroidLibXrayLite wrapper source.
3. Overrides `github.com/xtls/xray-core` with the pinned fork commit that
   contains Xray v26.12.22.
4. Resolves dependencies and verifies the selected Xray module version.
5. Preserves the existing geo assets, builds an API-24 AAR, checks its
   manifest and Java classes, and only then replaces `app/libs/libv2ray.aar`.

The archive includes the rebuilt AAR and the matching SHA-256 marker. Rebuild only when changing the native core.

## Pi56 validation

After rebuilding, run the config compatibility smoke test against the
checked-out AndroidLibXrayLite source:

```sh
cp native/xray/pi56_compat_test.go /path/to/AndroidLibXrayLite/
cd /path/to/AndroidLibXrayLite
go test -run TestPi56ConfigCompatibility -v .
```

A successful AAR build and smoke test are necessary but do not replace
on-device validation of VPN lifecycle, transport modes, and FinalMask behavior.


## Runtime diagnostics

SNI Spoofing logs are per connection and distinguish:
- `SNI IN`: client SNI and selected decoy SNI.
- `SNI BUILD`: the selected method actually constructed a replacement ClientHello/SNI.
- `SNI SEND`: the socket-write routine completed; this does not prove remote receipt.
- `SNI RESULT`: the first server response arrived or did not arrive. A first response is not proof that the TLS handshake completed.
- `uTLS SELECT`: fingerprint selected for each local SOCKS session, with profile index and rotation interval.

The app logs `Build-verified Xray core` only when the build script has generated the runtime marker after validating and installing the pinned AAR. If the marker is absent, the app explicitly logs that the packaged AAR version is unverified.


## Required Android APK build order

The APK Gradle `preBuild` task now depends on `verifyPinnedXrayAar`.
A normal APK build is intentionally blocked if the marker is absent, does not
name Xray-core v26.12.22 and the pinned commit, or its AAR SHA-256 differs.
For a fresh native rebuild followed by APK assembly, run

```sh
native/xray/build-android.sh
./gradlew :app:assembleDebug
```

This prevents an APK from being produced with the old bundled AAR while the
source tree merely claims the newer Xray version.


## Windows build note

The native Xray AAR script is Bash-based. On Windows, run it from WSL with the
project available under the WSL filesystem (recommended) or a mounted drive,
and configure the Linux Android SDK/NDK paths inside WSL. After it succeeds,
the generated marker is consumed by Gradle on the same project tree.

The Gradle verification task deliberately checks marker existence inside its
task action rather than declaring the not-yet-created marker as a mandatory
Gradle input. This avoids Gradle's opaque missing-input validation error and
prints the actionable message directing the developer to build the pinned AAR.

The legacy `build-pingng.bat` no longer checks the previous AAR's fixed SHA-256;
the authoritative version, commit and hash verification is performed by
`verifyPinnedXrayAar`.
