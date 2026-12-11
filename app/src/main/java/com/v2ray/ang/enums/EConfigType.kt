package com.v2ray.ang.enums

import com.v2ray.ang.AppConfig

enum class EConfigType(val value: Int, val protocolScheme: String) {
    VMESS(1, AppConfig.VMESS),
    CUSTOM(2, AppConfig.CUSTOM),
    SHADOWSOCKS(3, AppConfig.SHADOWSOCKS),
    SOCKS(4, AppConfig.SOCKS),
    VLESS(5, AppConfig.VLESS),
    TROJAN(6, AppConfig.TROJAN),
    WIREGUARD(7, AppConfig.WIREGUARD),
    /** Standalone AmneziaWG userspace tunnel; deliberately separate from Xray WireGuard. */
    AMNEZIAWG(12, AppConfig.AMNEZIAWG),

    //    TUIC(8, AppConfig.TUIC),
    HYSTERIA2(9, AppConfig.HYSTERIA2),
    HYSTERIA(900, AppConfig.HYSTERIA),
    HTTP(10, AppConfig.HTTP),
    /** Cloudflare WARP MASQUE over TCP/HTTP2, backed by the standalone core. */
    WARP(11, AppConfig.WARP),
    /** Imported OpenVPN profile; kept separate from Xray's CUSTOM JSON configs. */
    OPENVPN(13, "openvpn://"),
    MASQUE(14, "masque://"),
    CUSTOM_OUTBOUND(103, AppConfig.CUSTOM),
    POLICYGROUP(101, AppConfig.CUSTOM),
    PROXYCHAIN(102, AppConfig.CUSTOM);

    companion object {
        fun fromInt(value: Int) = entries.firstOrNull { it.value == value }
    }
}
