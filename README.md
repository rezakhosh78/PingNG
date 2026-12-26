<div align="center">

<img src="PingNG-black.png" alt="PingNG" width="120" />

# PingNG

### A v2rayNG fork with native Desync, WARP, the Oberon core, DNS tunnels, and Psiphon and Tor

Control connection behavior per profile, configure WARP tunnels, customize TLS, and troubleshoot from one Android client.

![Android](https://img.shields.io/badge/Platform-Android-3DDC84?logo=android&logoColor=white)
![Kotlin](https://img.shields.io/badge/Language-Kotlin-7F52FF?logo=kotlin&logoColor=white)
![Root](https://img.shields.io/badge/Root-Not%20Required-2EA44F)
![Desync](https://img.shields.io/badge/Desync-Native-0066CC)
![Psiphon](https://img.shields.io/badge/Psiphon-Supported-4177B6)
![Tor](https://img.shields.io/badge/Tor-Supported-7D4698)
![WARP](https://img.shields.io/badge/WARP-Supported-F38020)
![DNSTT](https://img.shields.io/badge/DNSTT-Supported-6554C0)
![MasterDNS](https://img.shields.io/badge/MasterDNS-Supported-009688)
[![Xray](https://img.shields.io/github/v/release/XTLS/Xray-core?label=Xray-core&color=blue)](https://github.com/XTLS/Xray-core/releases/latest)

**English** · [فارسی](README_FA.md)

</div>

---
## Support
TRON:
TUnX9wBWzhD2AK9GqB9FJekKaxCvYJNh18

Nowpayment:
https://nowpayments.io/donation/pingplas

## 🌟 Why PingNG?

PingNG is synced with v2rayNG and keeps its familiar experience while adding profile-aware Desync, WARP tunnels, AmneziaWG, MasterDNS, DNSTT, and Psiphon routing options. Settings are stored with the relevant profile and applied when it connects.

### At a glance

| Feature | v2rayNG | PingNG |
|---|:---:|:---:|
| Native Android Desync | — | ✅ |
| Desync settings | — | ✅ |
| SNI Spoofing Plus | — | ✅ |
| WARP Plus (Outer + Inner) | — | ✅ |
| MSP CORE | — | ✅ |
| WARP WireGuard | — | ✅ |
| WARP over AmneziaWG with the Oberon core | — | ✅ |
| WARP MASQUE/H2 | — | ✅ |
| MasterDNS profiles, Fast resolver cache, and live logs | — | ✅ |
| DNSTT DNS tunnels and DNSTT-to-SSH profiles | — | ✅ |
| AmneziaWG profiles | — | ✅ |
| OpenVPN profiles | — | ✅ |
| Psiphon over MasterDNS | — | ✅ |
| Psiphon over DNSTT | — | ✅ |
| Psiphon over VLESS | — | ✅ |
| Psiphon over AmneziaWG | — | ✅ |
| FinalMask controls and search for WARP profiles | — | ✅ |
| Psiphon CDN Fronting on profiles | — | ✅ |
| Psiphon over WARP, WARP Plus, and AmneziaWG | — | ✅ |
| Tor over MasterDNS | — | ✅ |
| Tor over DNSTT | — | ✅ |
| Tor over VLESS | — | ✅ |
| Tor over AmneziaWG | — | ✅ |
| WARP key registration through a proxy | — | ✅ |
| Smart custom Desync parameter editor | — | ✅ |
| Random multi-domain Fake SNI | — | ✅ |
| `unsafe` TLS fingerprint (PattNG) | — | ✅ |
| Editable Cipher Suites (PattNG) | — | ✅ |
| Traffic usage graph | — | ✅ |
| Connect through an HTTP proxy | — | ✅ |

## 🛡️ Desync Engine

The Desync engine runs natively on Android and does not require root access. Configure a Desync profile for a supported connection, and PingNG applies it when that profile starts. WARP MASQUE/H2 can route Desync through its outer TLS connection.

### Built-in profiles

| Profile | Intended use |
|---|---|
| **Off** | Start the configuration without Desync |
| **Light** | Minimal processing and broad compatibility |
| **Balanced** | A practical balance for everyday use |
| **Severe** | Stronger processing for more restricted networks |
| **Adaptive** | Behavior adjusted to the connection |
| **Custom** | Control the available parameters manually |

### Custom methods

- `Split`
- `Disorder`
- `Fake SNI`
- `Out of Band`
- `Disorder + Out of Band`

Only options relevant to the selected method are shown. Depending on the method, you can adjust values such as **Position**, **Fake TTL**, **Fake SNI**, **TLS Record Position**, and **Timeout**.

### Connection flow

```mermaid
flowchart LR
    A[Selected profile] --> B[Native Desync]
    B --> C[Local proxy route]
    C --> D[Xray connection]
```

If Desync is enabled, the engine must start and attach successfully. Otherwise, the VPN does not start, preventing a silent connection without the selected Desync behavior.

## 🌐 WARP

PingNG provides three WARP options:

- **WARP Plus** — Outer and Inner WARP profiles with endpoint discovery modes, verification, and FinalMask settings.
- **WARP WireGuard** — A single-hop WireGuard-based WARP profile with automatic account/key generation and endpoint scanning.
- **Oberon** — The WARP-over-AmneziaWG core, with configuration creation, endpoint scanning, and automatic route recovery.
- **WARP MASQUE/H2** — A standalone MASQUE tunnel over HTTP/2 with endpoint scanning and configurable SNI.

### Endpoint scanning and FinalMask

WARP scanning supports selectable modes and Custom endpoints. Verification uses endpoints discovered by the scan and reports progress from the candidates being tested. FinalMask fields and **Find FinalMask Setting** are available for WARP Plus and WARP WireGuard profiles.

### Oberon: WARP over AmneziaWG

Choose **Add [WARP AWG]** from the `+` menu to create an Oberon profile. The WARP configuration runs over AmneziaWG. The editor places the registration **Proxy** selector above the remark field. This proxy is used only to register the WARP account; it does not carry tunnel traffic.

Oberon can scan endpoints manually and show reachable results ranked by latency. **Auto Scan Endpoint** runs a scan on every connection and is enabled by default. After connecting, PingNG checks whether traffic can actually pass through the tunnel. If the route fails two consecutive checks, it switches to the next scanned endpoint when one is available. Automatic failover is limited to two switches per connection session.

### WARP key registration proxy

WARP profiles include a **Proxy** choice for account/key registration. **Auto** tries direct registration first, then falls back to the bundled **Proxy-1** VLESS profile when needed. Other available PingNG profiles can also be selected. The bundled registration proxy is used internally and is not added to the main configuration list.

## 🛡️ Psiphon and CDN Fronting

Psiphon can be enabled per configuration, including WARP and WARP Plus profiles. Choose **Auto**, **Direct**, or **CDN Fronting**:

- Enter custom CDN IP addresses and server names (SNI).
- Select built-in CDN edge lists or use the default lists.
- Route Psiphon through the configured HTTP CONNECT proxy when required.

## 🌐 MasterDNS

**Add [MasterDNS]** appears at the end of the profile menu. The client includes binaries for common Android architectures. While DNS resolvers are tested, PingNG shows live progress in **completed/total** format, such as `230/450`.

The MasterDNS editor also includes **Psiphon Over MasterDNS**, with a title and description specific to this connection. Fast mode can reuse saved valid resolvers and MTU results; the editor provides advanced settings and live, copyable logs.

## 📡 DNSTT

PingNG includes DNSTT profiles for DNS tunneling, including a mode that carries an SSH connection through the tunnel. The editor accepts the DNS tunnel details and, for SSH mode, the SSH account credentials. Connection logs report tunnel and SSH stages separately. DNSTT core libraries are bundled for common Android architectures.

## 🛡️ AmneziaWG

PingNG supports standalone AmneziaWG profiles. Import a `.conf` file or enter the interface, obfuscation, and peer settings in the dedicated editor. The AmneziaWG engine runs separately from Xray.

Enable **Psiphon Over AmneziaWG** in an AmneziaWG profile to chain TCP traffic through Psiphon and AmneziaWG. UDP and DNS use the AmneziaWG tunnel because Psiphon does not carry UDP traffic. The AmneziaWG profile's `AllowedIPs` still controls which destinations are routed through the tunnel.

## 🎲 Random multi-domain Fake SNI

Add multiple domains to **Fake SNI**, separated by commas:

```text
hcaptcha.com, speedtest.net, example.com
```

PingNG automatically:

- Converts spaces, new lines, semicolons, and `|` characters to comma separators.
- Removes duplicate entries.
- Selects one SNI randomly for every new connection.
- Keeps the selected SNI unchanged for the lifetime of that connection.

## 🔐 Extended TLS controls

- Adds `unsafe` to the available TLS fingerprint options (PattNG).
- Provides an editable **Cipher Suites** field (PattNG).
- Stores Cipher Suites with the selected profile.
- Applies the value to the generated Xray configuration.
- Preserves the value during supported import, export, and sharing flows.

## 🧩 Supported configuration types

Per-profile Desync is available for supported TCP/TLS configurations, including:

`VMess` · `VLESS` · `Shadowsocks` · `SOCKS` · `HTTP` · `Trojan` · `WARP MASQUE/H2`

## ✅ Verification notes

- Desync settings are stored per configuration and applied to the selected connection path.
- Display names map to the native methods without changing their runtime flags.
- Random Fake SNI selection has been confirmed through runtime logs.
- The Xray-core badge in the header displays the latest official release from [XTLS/Xray-core](https://github.com/XTLS/Xray-core/releases/latest); the core bundled in each app build depends on the binary included in that build.

Testing on multiple Android versions, device vendors, and network conditions is recommended before release.

## 🙏 Credits

- Useed [2dust/v2rayNG](https://github.com/2dust/v2rayNG), [WarpScout](https://github.com/vernette/warpscout), [usque](https://github.com/Abobo7/usque-android), [PattNG](https://github.com/patterniha/PattNG).
- PingNG development and interface: **ReZa Kh**.
- TLS improvements were inspired by contributions from the v2rayNG community.

## ⚠️ Disclaimer

Use this project only in accordance with the laws of your country and the terms of the services you connect to. You are responsible for your configuration and usage.

---

<div align="center">

Made with ❤️ for Iranian people

</div>
