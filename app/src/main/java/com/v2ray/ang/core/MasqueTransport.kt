package com.v2ray.ang.core

internal enum class MasqueTransport(val label: String, val group: String, val protocol: String) {
    H2("HTTP/2 (TCP)", "MASQUE/H2", "masque-h2"),
    H3("HTTP/3 (QUIC / UDP)", "MASQUE/H3", "masque");

    // usque uses HTTP/3 by default. --http2 switches its outer connection to TCP.
    fun flags(host: String): List<String> = buildList {
        if (this@MasqueTransport == H2) add("--http2")
        if (host.contains(':')) add("--ipv6")
    }

    companion object {
        fun from(http2: Boolean?) = if (http2 == false) H3 else H2
    }
}
