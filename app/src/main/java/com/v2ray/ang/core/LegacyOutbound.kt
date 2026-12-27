package com.v2ray.ang.core

import com.google.gson.JsonArray
import com.google.gson.JsonObject

/** Operate on runtime JSON only. Never silently discard extra servers or accounts. */
internal fun upgradeLegacyOutbound(out: JsonObject) {
    val protocol = out["protocol"]?.takeIf { it.isJsonPrimitive }?.asString?.lowercase()
    val settings = out["settings"]?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject()
    if (protocol == "blackhole") {
        val rule = JsonObject().apply {
            addProperty("action", "block")
            settings["response"]?.takeIf { it.isJsonObject && it.asJsonObject["type"]?.asString == "http" }
                ?.let { add("reply", it) }
        }
        out.addProperty("protocol", "freedom")
        out.add("settings", JsonObject().apply { add("firewall", JsonArray().apply { add(rule) }) })
        return
    }
    val key = when (protocol) {
        "vmess", "vless" -> "vnext"
        "trojan", "shadowsocks", "socks", "http" -> "servers"
        else -> return
    }
    if (!settings.has(key)) return
    fun only(parent: JsonObject, field: String): JsonObject? =
        parent[field]?.takeIf { it.isJsonArray }?.asJsonArray?.singleOrNull()
            ?.takeIf { it.isJsonObject }?.asJsonObject
    val server = only(settings, key) ?: return
    val user = if (server.has("users")) only(server, "users") ?: return else null
    val flat = settings.deepCopy().apply { remove(key) }
    for (source in listOfNotNull(server, user)) {
        for ((name, value) in source.entrySet()) {
            if (name == "users") continue
            if (flat.has(name) && flat[name] != value) return
            flat.add(name, value)
        }
    }
    out.add("settings", flat)
}
