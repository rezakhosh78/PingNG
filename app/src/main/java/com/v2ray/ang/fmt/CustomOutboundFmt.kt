package com.v2ray.ang.fmt

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.v2ray.ang.dto.V2rayConfig
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.util.JsonUtil

object CustomOutboundFmt {
    fun parse(str: String): ProfileItem {
        val raw = JsonParser.parseString(str).asJsonObject
        require(!raw.has("inbounds") && !raw.has("outbounds") && !raw.has("routing"))
        val protocol = raw.get("protocol")?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isString }?.asString
        require(!protocol.isNullOrBlank()) { "Missing outbound protocol" }
        val bean = runCatching { JsonUtil.fromJson(raw.toString(), V2rayConfig.OutboundBean::class.java) }.getOrNull()
        return ProfileItem.create(EConfigType.CUSTOM_OUTBOUND).apply {
            remarks = raw.get("tag")?.takeIf { it.isJsonPrimitive }?.asString?.takeIf { it.isNotBlank() } ?: protocol
            server = bean?.getServerAddress()
            serverPort = bean?.getServerPort()?.toString()
            customOutboundJson = raw.toString()
        }
    }

    fun toOutbound(profile: ProfileItem): V2rayConfig.OutboundBean? {
        val raw = JsonUtil.parseString(profile.customOutboundJson) ?: return null
        com.v2ray.ang.core.upgradeLegacyOutbound(raw)
        val protocol = raw.get("protocol")?.takeIf { it.isJsonPrimitive }?.asString ?: return null
        val bean = runCatching { JsonUtil.fromJson(raw.toString(), V2rayConfig.OutboundBean::class.java) }.getOrNull()
            ?: V2rayConfig.OutboundBean(protocol = protocol)
        bean.rawOutbound = raw
        return bean
    }

    fun materialize(bean: V2rayConfig.OutboundBean): JsonObject? = bean.rawOutbound?.deepCopy()?.apply {
        addProperty("tag", bean.tag)
        // The chain builder may attach a dialer proxy to the typed object.
        bean.streamSettings?.sockopt?.dialerProxy?.let { dialer ->
            val stream = get("streamSettings")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also { add("streamSettings", it) }
            val sockopt = stream.get("sockopt")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also { stream.add("sockopt", it) }
            sockopt.addProperty("dialerProxy", dialer)
        }
        bean.streamSettings?.sockopt?.mark?.let { mark ->
            val stream = get("streamSettings")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also { add("streamSettings", it) }
            val sockopt = stream.get("sockopt")?.takeIf { it.isJsonObject }?.asJsonObject ?: JsonObject().also { stream.add("sockopt", it) }
            sockopt.addProperty("mark", mark)
        }
    }
}
