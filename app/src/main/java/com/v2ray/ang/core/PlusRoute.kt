package com.v2ray.ang.core

import android.content.*
import android.database.Cursor
import android.net.Uri
import android.os.Bundle
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.plus.Engine
import org.json.JSONObject

object PlusRoute {
    const val DEFAULT_SNI = "chatgpt.com"
    const val DEFAULT_METHOD = "spoof-ClientHello"

    fun normalize(raw: String, enabled: Boolean = false): String {
        val d = runCatching { JSONObject(raw) }.getOrElse { return raw }
        if (!enabled && d.length() == 0) return "{}"
        if (d.optString("sni").isBlank()) d.put("sni", DEFAULT_SNI)
        // Default uTLS selection; preserve an explicitly saved selection.
        if (!d.has("utls")) d.put("utls", "chrome, firefox")
        if (!d.has("utlsRotate")) d.put("utlsRotate", true)
        if (!d.has("adaptiveSend")) d.put("adaptiveSend", true)
        for (k in listOf("ip","sni")) {
            d.put(k,PlusLists.parse(d.optString(k),k == "ip").joinToString(", "))
        }
        for ((key,value) in mapOf("method" to DEFAULT_METHOD,"drop" to "ttl","pause" to "30",
                "lead" to "3","mss" to "150","ipMinutes" to "5","sniMinutes" to "5","utlsMinutes" to "5")) {
            if (d.optString(key).isBlank()) d.put(key,value)
            if (key.endsWith("Minutes")) {
                val n = d.optString(key).trim().map { it.digitToIntOrNull()?.digitToChar() ?: it }.joinToString("")
                d.put(key, if (!d.optBoolean(key.removeSuffix("Minutes")+"Rotate") && (n.toIntOrNull() ?: 0) <= 0) value else n)
            }
        }
        d.remove("socks")
        val method = d.optString("method")
        if (method in listOf("plain-white","name-case","name-dot")) d.put("method","spoof-sni")
        if (method != "noise-custom") d.remove("noise")
        if (method != "hide-mss") d.remove("mss")
        if (method != "hide-urgent-lead") d.remove("lead")
        if (!method.startsWith("hide-")) d.remove("cut")
        if ((method.startsWith("noise-") && method != "noise-custom") ||
            method in listOf("spoof-get","spoof-post","spoof-ws","spoof-masque","spoof-tls")) {
            if (d.optString("bytes").isBlank()) d.put("bytes","1200")
        } else if (method != "noise-custom") d.remove("bytes")
        if (d.optString("drop") !in listOf("ttl","PostTTLBreak_Method2")) d.remove("ttl")
        return d.toString()
    }

    fun valid(p: ProfileItem): Boolean = runCatching {
        val d = JSONObject(normalize(p.plusJson ?: "{}", true))
        val names = d.optString("sni").trim().split(Regex("[,،\\s]+"))
        BepassSettings.isSupported(p) && !p.bepassEnabled && !p.torEnabled && !p.psiphonEnabled &&
            !PingNgCompat.isNativeDesyncEnabled(p) && !BepassSettings.hasTcpFinalMask(p) &&
            names.all(PlusLists::validName) && PlusLists.parse(d.optString("ip"),true).all(PlusLists::validIp) &&
            listOf("ipMinutes","sniMinutes","utlsMinutes").all { (d.optString(it,"5").toIntOrNull() ?: 0) > 0 } &&
            (d.optString("lport").isBlank() || (d.optString("lport").toIntOrNull() ?: 0) in 1024..65535)
    }.getOrDefault(false)

    fun attach(c: Context,p: ProfileItem,raw: String): String {
        check(valid(p)) { "Invalid SNI Spoofing Plus settings or conflicting proxy" }
        return Engine.start(c,raw,normalize(p.plusJson ?: "{}", true),p.server.orEmpty(),p.serverPort?.toIntOrNull() ?: 443,p.sni.orEmpty())
    }
}

// This private provider runs beside the VPN. No file or exported broadcast carries logs.
class PlusLogs : ContentProvider() {
    override fun onCreate() = true
    override fun call(method: String,arg: String?,extras: Bundle?) = Bundle().apply {
        putString("data",Engine.logs(requireNotNull(context),method))
    }
    override fun query(uri: Uri,projection: Array<out String>?,selection: String?,selectionArgs: Array<out String>?,sortOrder: String?): Cursor? = null
    override fun getType(uri: Uri): String? = null
    override fun insert(uri: Uri,values: ContentValues?): Uri? = null
    override fun delete(uri: Uri,selection: String?,selectionArgs: Array<out String>?) = 0
    override fun update(uri: Uri,values: ContentValues?,selection: String?,selectionArgs: Array<out String>?) = 0
}
