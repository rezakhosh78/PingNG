package com.v2ray.ang.handler

import android.content.Context
import android.graphics.Bitmap
import android.text.TextUtils
import com.v2ray.ang.AppConfig
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.core.CoreConfigManager
import com.v2ray.ang.core.MasterDnsBridge
import com.v2ray.ang.core.SoarBridge
import com.v2ray.ang.core.SoarShareCodec
import com.v2ray.ang.core.OpenVpnShareCodec
import com.v2ray.ang.core.isInvalidPingResult
import com.v2ray.ang.core.MasterDnsShareCodec
import com.v2ray.ang.core.WarpMasqueConfig
import com.v2ray.ang.core.WarpPlusConfig
import com.v2ray.ang.core.WarpShareCodec
import com.v2ray.ang.core.WarpWireGuardConfig
import com.v2ray.ang.dto.SubscriptionUpdateResult
import com.v2ray.ang.dto.UrlContentRequest
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.dto.entities.SubscriptionCache
import com.v2ray.ang.dto.entities.SubscriptionItem
import com.v2ray.ang.dto.entities.SubscriptionUsageInfo
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.extension.isNotNullEmpty
import com.v2ray.ang.fmt.CustomFmt
import com.v2ray.ang.fmt.CustomOutboundFmt
import com.v2ray.ang.fmt.MasqueFmt
import com.v2ray.ang.fmt.Hysteria2Fmt
import com.v2ray.ang.fmt.ShadowsocksFmt
import com.v2ray.ang.fmt.SocksFmt
import com.v2ray.ang.fmt.TrojanFmt
import com.v2ray.ang.fmt.V2rayNFmt
import com.v2ray.ang.fmt.VlessFmt
import com.v2ray.ang.fmt.VmessFmt
import com.v2ray.ang.fmt.WireguardFmt
import com.v2ray.ang.fmt.AmneziaWgFmt
import com.v2ray.ang.fmt.VpnAwgUriFmt
import com.v2ray.ang.util.HttpUtil
import com.v2ray.ang.util.JsonUtil
import com.v2ray.ang.util.LogUtil
import com.v2ray.ang.util.QRCodeDecoder
import com.v2ray.ang.util.SubscriptionNoticeParser
import com.v2ray.ang.util.Utils
import okhttp3.Headers
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import java.net.URI

object AngConfigManager {

    private data class ParsedProfile(
        val profile: ProfileItem,
        val rawConfig: String? = null,
    )

    // Parser mapping for different config types (lazy initialized)
    private val configFmtParsers: Map<String, (String) -> ProfileItem?> by lazy {
        mapOf(
            "vpn://" to VpnAwgUriFmt::parse,
            SoarShareCodec.PREFIX to SoarShareCodec::decode,
            SoarShareCodec.LEGACY_PREFIX to SoarShareCodec::decode,
            MasterDnsShareCodec.DNSTT_PREFIX to MasterDnsShareCodec::decode,
            MasterDnsShareCodec.MASTER_DNS_PREFIX to MasterDnsShareCodec::decode,
            MasterDnsShareCodec.COMPACT_PREFIX_V2 to MasterDnsShareCodec::decode,
            MasterDnsShareCodec.COMPACT_PREFIX to MasterDnsShareCodec::decode,
            MasterDnsShareCodec.PREFIX to MasterDnsShareCodec::decode,
            OpenVpnShareCodec.PREFIX to OpenVpnShareCodec::parse,
            EConfigType.VMESS.protocolScheme to VmessFmt::parse,
            EConfigType.SHADOWSOCKS.protocolScheme to ShadowsocksFmt::parse,
            EConfigType.SOCKS.protocolScheme to SocksFmt::parse,
            AppConfig.SOCKS4 to SocksFmt::parse,
            AppConfig.SOCKS5 to SocksFmt::parse,
            EConfigType.TROJAN.protocolScheme to TrojanFmt::parse,
            EConfigType.VLESS.protocolScheme to VlessFmt::parse,
            EConfigType.WIREGUARD.protocolScheme to WireguardFmt::parse,
            EConfigType.HYSTERIA2.protocolScheme to Hysteria2Fmt::parse,
            AppConfig.HY2 to Hysteria2Fmt::parse,
            EConfigType.MASQUE.protocolScheme to MasqueFmt::parse,
            AppConfig.V2RAYNFMTS to V2rayNFmt::parse
        )
    }

    /**
     * Shares the configuration to the clipboard.
     *
     * @param context The context.
     * @param guid The GUID of the configuration.
     * @return The result code.
     */
    fun share2Clipboard(context: Context, guid: String): Int {
        try {
            val conf = shareConfig(guid)
            if (TextUtils.isEmpty(conf)) {
                return -1
            }

            Utils.setClipboard(context, conf)

        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to share config to clipboard", e)
            return -1
        }
        return 0
    }

    /**
     * Shares non-custom configurations to the clipboard.
     *
     * @param context The context.
     * @param serverList The list of server GUIDs.
     * @return The number of configurations shared.
     */
    fun shareNonCustomConfigsToClipboard(context: Context, serverList: List<String>): Int {
        try {
            val sb = StringBuilder()
            for (guid in serverList) {
                val url = shareConfig(guid)
                if (TextUtils.isEmpty(url)) {
                    continue
                }
                sb.append(url)
                sb.appendLine()
            }
            if (sb.count() > 0) {
                Utils.setClipboard(context, sb.toString())
            }
            return sb.lines().count() - 1
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to share non-custom configs to clipboard", e)
            return -1
        }
    }

    /**
     * Shares the configuration as a QR code.
     *
     * @param guid The GUID of the configuration.
     * @return The QR code bitmap.
     */
    fun share2QRCode(guid: String): Bitmap? {
        try {
            val profile = MmkvManager.decodeServerConfig(guid) ?: return null
            val conf = shareConfig(guid)
            if (TextUtils.isEmpty(conf)) {
                return null
            }
            val errorCorrection = if (SoarBridge.isProfile(profile)) {
                ErrorCorrectionLevel.L
            } else {
                ErrorCorrectionLevel.M
            }
            return QRCodeDecoder.createQRCode(conf, errorCorrectionLevel = errorCorrection)

        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to share config as QR code", e)
            return null
        }
    }

    /**
     * Shares the full content of the configuration to the clipboard.
     *
     * @param context The context.
     * @param guid The GUID of the configuration.
     * @return The result code.
     */
    fun shareFullContent2Clipboard(context: Context, guid: String?): Int {
        try {
            if (guid == null) return -1
            val profile = MmkvManager.decodeServerConfig(guid) ?: return -1
            if (MasterDnsBridge.isProfile(profile) || SoarBridge.isProfile(profile)) return -1
            if (profile.configType == EConfigType.OPENVPN) {
                Utils.setClipboard(context, profile.openVpnConfig.orEmpty())
                return 0
            }
            if (profile.configType == EConfigType.AMNEZIAWG) {
                val rawConfig = profile.amneziawgConfig ?: MmkvManager.decodeServerRaw(guid)
                    ?: return -1
                Utils.setClipboard(context, rawConfig)
                return 0
            }
            val result = CoreConfigManager.getV2rayConfig(context, guid)
            if (result.status) {
                Utils.setClipboard(context, result.content)
            } else {
                return -1
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to share full content to clipboard", e)
            return -1
        }
        return 0
    }

    /**
     * Shares the configuration.
     *
     * @param guid The GUID of the configuration.
     * @return The configuration string.
     */
    private fun shareConfig(guid: String): String {
        try {
            val config = MmkvManager.decodeServerConfig(guid) ?: return ""

            if (config.configType == EConfigType.CUSTOM_OUTBOUND) return config.customOutboundJson.orEmpty()
            if (config.configType == EConfigType.MASQUE) return config.configType.protocolScheme + MasqueFmt.toUri(config)
            if (SoarBridge.isProfile(config)) {
                return SoarShareCodec.encode(config)
            }
            if (MasterDnsBridge.isProfile(config)) {
                return MasterDnsShareCodec.encode(config)
            }
            if (config.configType == EConfigType.OPENVPN) {
                return OpenVpnShareCodec.encode(config)
            }
            if (config.configType == EConfigType.WARP) {
                return WarpShareCodec.encodeMasque(config)
            }
            if (WarpWireGuardConfig.isProfile(config)) {
                return WarpShareCodec.encodeWireGuard(config)
            }
            if (config.configType == EConfigType.AMNEZIAWG) {
                return config.amneziawgConfig.orEmpty()
            }
            if (config.configType == EConfigType.PROXYCHAIN &&
                WarpPlusConfig.isDescription(config.description)
            ) {
                val managed = MmkvManager.decodeAllServerList()
                    .mapNotNull { childGuid ->
                        MmkvManager.decodeServerConfig(childGuid)?.let { childGuid to it }
                    }
                    .filter { (_, child) -> child.managedBy == guid }
                val names = config.chainMemberRemarks().map(String::trim).filter(String::isNotBlank)
                val ordered = names.mapNotNull { name ->
                    managed.firstOrNull { (_, child) -> child.remarks == name }
                }.ifEmpty { managed }
                if (ordered.size >= 2) {
                    val legacyOuterFirst = config.description == WarpPlusConfig.LEGACY_DESCRIPTION
                    val outerIndex = if (legacyOuterFirst) 0 else 1
                    val innerIndex = if (legacyOuterFirst) 1 else 0
                    return WarpShareCodec.encodePlus(
                        config,
                        ordered[innerIndex].second,
                        ordered[outerIndex].second,
                    )
                }
            }

            return config.configType.protocolScheme + when (config.configType) {
                EConfigType.VMESS -> VmessFmt.toUri(config)
                EConfigType.SHADOWSOCKS -> ShadowsocksFmt.toUri(config)
                EConfigType.SOCKS -> SocksFmt.toUri(config)
                EConfigType.VLESS -> VlessFmt.toUri(config)
                EConfigType.TROJAN -> TrojanFmt.toUri(config)
                EConfigType.WIREGUARD -> WireguardFmt.toUri(config)
                EConfigType.HYSTERIA2 -> Hysteria2Fmt.toUri(config)
                else -> {}
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to share config for GUID: $guid", e)
            return ""
        }
    }

    /**
     * Imports a batch of configurations.
     *
     * @param server The server string.
     * @param subid The subscription ID.
     * @param append Whether to append the configurations.
     * @return A pair containing the number of configurations and subscriptions imported.
     */
    fun importBatchConfig(
        server: String?,
        subid: String,
        append: Boolean,
        forceAmneziaWg: Boolean = false,
    ): Pair<Int, Int> {
        return try {
            val warpShareCount = importWarpShare(server, subid, append)
            if (warpShareCount > 0) return warpShareCount to 0

            val decoded = Utils.decode(server)
            var count = if (forceAmneziaWg) {
                // The dedicated + action always creates the separate AWG type,
                // even when its .conf contains only standard WireGuard keys.
                parseCustomConfigServer(decoded, subid, append, forceAmneziaWg = true)
                    .takeIf { it > 0 }
                    ?: if (decoded != server) {
                        parseCustomConfigServer(server, subid, append, forceAmneziaWg = true)
                    } else {
                        0
                    }
            } else {
                var parsed = parseBatchConfig(decoded, subid, append)
                if (parsed <= 0 && decoded != server) {
                    parsed = parseCustomConfigServer(decoded, subid, append)
                }
                if (parsed <= 0) {
                    parsed = parseBatchConfig(server, subid, append)
                }
                if (parsed <= 0) {
                    parsed = parseCustomConfigServer(server, subid, append)
                }
                parsed
            }

            var countSub = parseBatchSubscription(server)
            if (countSub <= 0) {
                countSub = parseBatchSubscription(Utils.decode(server))
            }
            if (countSub > 0) {
                updateConfigViaSubAll()
            }

            count to countSub
        } catch (e: ProfileStorageException) {
            LogUtil.e(AppConfig.TAG, "Failed to store imported profiles", e)
            0 to 0
        }
    }

    /** Imports PingNG's dedicated WARP/WARP Plus URI without exposing JSON. */
    private fun importWarpShare(server: String?, subid: String, append: Boolean): Int {
        val decoded = listOfNotNull(server, Utils.decode(server))
            .flatMap { it.lines() }
            .map(String::trim)
            .filter(String::isNotBlank)
            .distinct()
            .mapNotNull { WarpShareCodec.decode(it) }
        if (decoded.isEmpty()) return 0

        val profiles = linkedMapOf<String, ProfileItem>()
        val visibleGuids = mutableListOf<String>()
        decoded.forEach { shared ->
            when (shared) {
                is WarpShareCodec.Decoded.Masque -> {
                    val guid = Utils.getUuid()
                    val profile = shared.profile.apply {
                        subscriptionId = subid
                        description = WarpMasqueConfig.DESCRIPTION
                        warpMasqueEndpointCandidates = warpMasqueEndpointCandidates
                            .takeUnless { it.isNullOrBlank() } ?: WarpMasqueConfig.DEFAULT_ENDPOINTS
                        warpMasquePrimaryEndpoint = warpMasquePrimaryEndpoint
                            .takeUnless { it.isNullOrBlank() } ?: WarpMasqueConfig.DEFAULT_ENDPOINT
                        warpMasqueEndpointPort = warpMasqueEndpointPort ?: WarpMasqueConfig.DEFAULT_PORT
                        warpMasqueEndpointMode = warpMasqueEndpointMode
                            ?: WarpMasqueConfig.ENDPOINT_MODE_AUTO
                        warpMasqueSni = WarpMasqueConfig.normalizeSni(warpMasqueSni)
                        warpMasqueDns = warpMasqueDns.takeUnless { it.isNullOrBlank() } ?: WarpMasqueConfig.DEFAULT_DNS
                    }
                    profiles[guid] = profile
                    visibleGuids += guid
                }

                is WarpShareCodec.Decoded.WireGuard -> {
                    val guid = Utils.getUuid()
                    val profile = shared.profile.apply {
                        subscriptionId = subid
                        description = WarpWireGuardConfig.DESCRIPTION
                        remarks = remarks.ifBlank { "WARP WireGuard" }
                    }
                    profiles[guid] = profile
                    visibleGuids += guid
                }

                is WarpShareCodec.Decoded.Plus -> {
                    val parentGuid = Utils.getUuid()
                    val innerGuid = Utils.getUuid()
                    val outerGuid = Utils.getUuid()
                    val suffix = parentGuid.take(8)
                    val baseRemark = shared.parent.remarks.ifBlank { "WARP Plus" }
                    val innerRemark = "$baseRemark • Inner WARP • $suffix"
                    val outerRemark = "$baseRemark • Outer WARP • $suffix"
                    val inner = shared.inner.apply {
                        subscriptionId = subid
                        managedBy = parentGuid
                        remarks = innerRemark
                    }
                    val outer = shared.outer.apply {
                        subscriptionId = subid
                        managedBy = parentGuid
                        remarks = outerRemark
                    }
                    val parent = shared.parent.apply {
                        subscriptionId = subid
                        description = WarpPlusConfig.DESCRIPTION
                        proxyChainProfiles = "$innerRemark,$outerRemark"
                proxyChainProfileList = listOf(innerRemark, outerRemark)
                        warpEndpointTestEnabled = true
                        warpSkipEndpointTestOnce = false
                    }
                    // saveServerProfiles publishes each entry at index zero;
                    // parent is inserted last so the visible selection is the
                    // parent rather than one of its hidden WireGuard layers.
                    profiles[outerGuid] = outer
                    profiles[innerGuid] = inner
                    profiles[parentGuid] = parent
                    visibleGuids += parentGuid
                }
            }
        }
        MmkvManager.saveServerProfiles(profiles, emptyMap(), subid, append)
        visibleGuids.lastOrNull()?.let(MmkvManager::setSelectServer)
        return decoded.size
    }

    /**
     * Parses a batch of subscriptions.
     *
     * @param servers The servers string.
     * @return The number of subscriptions parsed.
     */
    private fun parseBatchSubscription(servers: String?): Int {
        try {
            if (servers == null) {
                return 0
            }

            var count = 0
            servers.lines()
                .distinct()
                .forEach { str ->
                    if (Utils.isValidSubUrl(str)) {
                        count += importUrlAsSubscription(str)
                    }
                }
            return count
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to parse batch subscription", e)
        }
        return 0
    }

    /**
     * Parses a batch of configurations.
     *
     * @param servers The servers string.
     * @param subid The subscription ID.
     * @param append Whether to append the configurations.
     * @return The number of configurations parsed.
     */
    private fun parseBatchConfig(servers: String?, subid: String, append: Boolean): Int {
        try {
            if (servers == null) {
                return 0
            }
            val subItem = MmkvManager.decodeSubscription(subid)

            // Parse all configs first (no I/O during parsing)
            val configs = mutableListOf<ProfileItem>()
            val lines = servers.lines().map { it.trim() }.distinct().reversed()
            val innerLines = lines.filter { it.startsWith(AppConfig.V2RAYNFMTS, ignoreCase = true) }
            val innerProfiles = V2rayNFmt.parse(innerLines, subid)
            var innerAdded = false
            lines.forEach { line ->
                if (line.startsWith(AppConfig.V2RAYNFMTS, ignoreCase = true)) {
                    if (!innerAdded) {
                        innerAdded = true
                        innerProfiles.forEach { profile ->
                            profile.subscriptionId = subid
                            if (profile.description.isNullOrBlank()) profile.description = generateDescription(profile)
                            val filter = subItem?.filter.orEmpty()
                            if (filter.isBlank() || runCatching { Regex(filter).containsMatchIn(profile.remarks) }.getOrDefault(false)) configs.add(profile)
                        }
                    }
                } else parseConfig(line, subid, subItem)?.let(configs::add)
            }

            if (configs.isNotEmpty()) {
                commitProfiles(
                    configs = configs.map { ParsedProfile(it, it.customOutboundJson) },
                    subid = subid,
                    append = append,
                )
            }

            return configs.size
        } catch (e: ProfileStorageException) {
            throw e
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to parse batch config", e)
        }
        return 0
    }

    /**
     * Commits parsed profiles before removing the profiles they replace.
     *
     * @param configs The parsed profiles to save.
     * @param subid The subscription ID.
     * @param append Whether to append to the existing server list.
     */
    private fun commitProfiles(
        configs: List<ParsedProfile>,
        subid: String,
        append: Boolean,
    ) {
        val keyToProfile = linkedMapOf<String, ProfileItem>()
        val rawConfigs = mutableMapOf<String, String>()

        configs.forEach { parsed ->
            val key = Utils.getUuid()
            keyToProfile[key] = parsed.profile
            parsed.rawConfig?.let { raw -> rawConfigs[key] = raw }
        }

        MmkvManager.saveServerProfiles(
            profiles = keyToProfile,
            rawConfigs = rawConfigs,
            subscriptionId = subid,
            append = append,
        )
    }

    /**
     * Parses a custom configuration server.
     *
     * @param server The server string.
     * @param subid The subscription ID.
     * @param append Whether to append the configurations.
     * @return The number of configurations parsed.
     */
    private fun parseCustomConfigServer(
        server: String?,
        subid: String,
        append: Boolean,
        forceAmneziaWg: Boolean = false,
    ): Int {
        if (server == null) {
            return 0
        }
        if (!forceAmneziaWg) {
            val outboundProfiles = runCatching {
                val json = com.google.gson.JsonParser.parseString(server)
                val entries = if (json.isJsonArray) json.asJsonArray.toList() else listOf(json)
                entries.map { entry -> CustomOutboundFmt.parse(entry.toString()) }
            }.getOrNull()
            if (!outboundProfiles.isNullOrEmpty()) {
                val parsed = outboundProfiles.asReversed().map { profile ->
                    profile.subscriptionId = subid
                    profile.description = generateDescription(profile)
                    ParsedProfile(profile, profile.customOutboundJson)
                }
                commitProfiles(parsed, subid, append)
                return parsed.size
            }
        }
        if (!forceAmneziaWg && server.contains("inbounds")
            && server.contains("outbounds")
            && server.contains("routing")
        ) {
            try {
                val serverList: Array<Any> =
                    JsonUtil.fromJson(server, Array<Any>::class.java) ?: arrayOf()

                if (serverList.isNotEmpty()) {
                    val configs = serverList.reversed().map { srv ->
                        val config = CustomFmt.parse(JsonUtil.toJson(srv))
                        config.subscriptionId = subid
                        config.description = generateDescription(config)
                        ParsedProfile(
                            profile = config,
                            rawConfig = JsonUtil.toJsonPretty(srv) ?: "",
                        )
                    }
                    commitProfiles(configs, subid, append)
                    return configs.size
                }
            } catch (e: ProfileStorageException) {
                throw e
            } catch (e: Exception) {
                LogUtil.e(AppConfig.TAG, "Failed to parse custom config server JSON array", e)
            }

            try {
                // For compatibility
                val config = CustomFmt.parse(server)
                config.subscriptionId = subid
                config.description = generateDescription(config)
                commitProfiles(
                    configs = listOf(ParsedProfile(config, server)),
                    subid = subid,
                    append = append,
                )
                return 1
            } catch (e: ProfileStorageException) {
                throw e
            } catch (e: Exception) {
                LogUtil.e(AppConfig.TAG, "Failed to parse custom config server as single config", e)
            }
            return 0
        } else if (server.lineSequence()
                .map { it.trim().removePrefix("\uFEFF").trimStart() }
                .firstOrNull { it.isNotEmpty() && !it.startsWith("#") && !it.startsWith(";") }
                ?.substringBefore('#')?.trim()?.equals("[Interface]", ignoreCase = true) == true &&
            server.lineSequence().any { it.trim().equals("[Peer]", ignoreCase = true) }
        ) {
            try {
                // AWG keeps the WireGuard INI shape. Detect AWG-only keys first so
                // these files never enter Xray's regular WireGuard outbound path.
                val config = if (forceAmneziaWg || AmneziaWgFmt.isAmneziaWgConfig(server)) {
                    AmneziaWgFmt.parse(server, forceAmneziaWg = true)
                        ?: error("AmneziaWG configuration is incomplete or invalid")
                } else {
                    WireguardFmt.parseWireguardConfFile(server)
                }
                config.subscriptionId = subid
                config.description = generateDescription(config)
                commitProfiles(
                    configs = listOf(ParsedProfile(config, server)),
                    subid = subid,
                    append = append,
                )
                return 1
            } catch (e: ProfileStorageException) {
                throw e
            } catch (e: Exception) {
                LogUtil.e(AppConfig.TAG, "Failed to parse WireGuard config file", e)
            }
            return 0
        } else {
            return 0
        }
    }

    /**
     * Parses the configuration from a QR code or string.
     * Only parses and returns ProfileItem, does not save.
     *
     * @param str The configuration string.
     * @param subid The subscription ID.
     * @param subItem The subscription item.
     * @return The parsed ProfileItem or null if parsing fails or filtered out.
     */
    private fun parseConfig(
        str: String?,
        subid: String,
        subItem: SubscriptionItem?
    ): ProfileItem? {
        try {
            if (str == null || TextUtils.isEmpty(str)) {
                return null
            }

            val config = if (str.trimStart().startsWith("{")) {
                runCatching { CustomOutboundFmt.parse(str) }.getOrNull()
            } else configFmtParsers.firstNotNullOfOrNull { (scheme, parser) ->
                if (str.startsWith(scheme, ignoreCase = true)) parser(str) else null
            }

            if (config == null) {
                return null
            }

            // Apply filter
            if (subItem?.filter.isNotNullEmpty() && config.remarks.isNotNullEmpty()) {
                val matched = Regex(pattern = subItem?.filter.orEmpty())
                    .containsMatchIn(input = config.remarks)
                if (!matched) return null
            }

            config.subscriptionId = subid
            config.description = if (SoarBridge.isProfile(config)) {
                SoarBridge.LABEL
            } else if (MasterDnsBridge.isProfile(config)) {
                when (config.description) {
                    MasterDnsBridge.DNSTT -> MasterDnsBridge.DNSTT
                    else -> MasterDnsBridge.LABEL
                }
            } else generateDescription(config)

            if (str.startsWith(AppConfig.V2RAYNFMTS, ignoreCase = true)
                && config.policyGroupSubscriptionId == "self"
            ) {
                config.policyGroupSubscriptionId = subid
            }

            return config
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to parse config", e)
            return null
        }
    }

    /**
     * Updates the configuration via all subscriptions.
     *
     * @return Detailed result of the subscription update operation.
     */
    fun updateConfigViaSubAll(): SubscriptionUpdateResult {
        return try {
            val subscriptions = MmkvManager.decodeSubscriptions()
            subscriptions.fold(SubscriptionUpdateResult()) { acc, subscription ->
                acc + updateConfigViaSub(subscription)
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to update config via all subscriptions", e)
            SubscriptionUpdateResult()
        }
    }

    /**
     * Updates the configuration via a subscription.
     *
     * @param it The subscription item.
     * @return Subscription update result.
     */
    fun updateConfigViaSub(it: SubscriptionCache): SubscriptionUpdateResult {
        try {
            // Check if disabled
            if (!it.subscription.enabled) {
                return SubscriptionUpdateResult(skipCount = 1)
            }

            // Validate subscription info
            if (TextUtils.isEmpty(it.guid)
                || TextUtils.isEmpty(it.subscription.remarks)
                || TextUtils.isEmpty(it.subscription.url)
            ) {
                return SubscriptionUpdateResult(skipCount = 1)
            }

            val url = HttpUtil.toIdnUrl(it.subscription.url)
            if (!Utils.isValidUrl(url)) {
                return SubscriptionUpdateResult(failureCount = 1)
            }
            if (!it.subscription.allowInsecureUrl) {
                if (!Utils.isValidSubUrl(url)) {
                    return SubscriptionUpdateResult(failureCount = 1)
                }
            }
            LogUtil.i(AppConfig.TAG, url)
            // Keep the upstream v2rayNG identity for the default subscription
            // request. Some providers return only a partial node list to other
            // client names, while the subscription editor can still override it.
            val upstreamVersion = BuildConfig.VERSION_NAME
                .removePrefix("v")
                .substringBefore("-")
            val userAgent = it.subscription.userAgent?.takeIf(String::isNotBlank)
                ?: "v2rayNG/$upstreamVersion"
            val requestHeaders = it.subscription.requestHeaders
            val proxyUsername = SettingsManager.getSocksUsername()
            val proxyPassword = SettingsManager.getSocksPassword()
            var usageInfo: SubscriptionUsageInfo? = null
            val captureUsageInfo: (Headers) -> Unit = { headers ->
                usageInfo = SubscriptionInfoParser.parse(
                    userInfo = headers["Subscription-Userinfo"],
                    profileTitle = headers["Profile-Title"],
                    supportUrl = headers["Support-Url"],
                    webPageUrl = headers["Profile-Web-Page-Url"],
                )
            }

            var response = try {
                val httpPort = SettingsManager.getHttpPort()
                HttpUtil.getUrlContentWithUserAgentAndHeaders(
                    UrlContentRequest(
                        url = url,
                        userAgent = userAgent,
                        requestHeaders = requestHeaders,
                        timeout = 15000,
                        httpPort = httpPort,
                        proxyUsername = proxyUsername,
                        proxyPassword = proxyPassword
                    ),
                    captureUsageInfo
                )
            } catch (e: Exception) {
                LogUtil.e(AppConfig.ANG_PACKAGE, "Update subscription: proxy not ready or other error", e)
                null
            }
            if (response?.content.isNullOrEmpty()) {
                response = try {
                    HttpUtil.getUrlContentWithUserAgentAndHeaders(
                        UrlContentRequest(
                            url = url,
                            userAgent = userAgent,
                            requestHeaders = requestHeaders
                        ),
                        captureUsageInfo
                    )
                } catch (e: Exception) {
                    LogUtil.e(AppConfig.TAG, "Update subscription: Failed to get URL content with user agent", e)
                    null
                }
            }
            val configText = response?.content.orEmpty()
            if (configText.isEmpty()) {
                return SubscriptionUpdateResult(failureCount = 1)
            }

            // Snapshot the callback result before entering the metadata closure.
            // The callback mutates usageInfo while the request is in flight, so
            // Kotlin cannot smart-cast that captured variable inside the closure.
            val parsedUsageInfo = usageInfo

            // Persist provider metadata as soon as the HTTP response is valid.
            // Parsing the server list and displaying the notice are independent:
            // a provider may return a notice even when its payload contains no
            // currently usable profiles.
            response?.let { httpResponse ->
                // Use the provider title when it is advertised. If the
                // response has no title, keep the existing subscription remark.
                // Editing an alias while the request is in flight must also survive.
                val current = MmkvManager.decodeSubscription(it.guid)
                    ?: return SubscriptionUpdateResult(failureCount = 1)
                if (current.url != it.subscription.url) return SubscriptionUpdateResult(failureCount = 1)
                it.subscription.customRemarks = current.customRemarks
                it.subscription.customNotice = current.customNotice
                it.subscription.providerRemarks = current.providerRemarks
                it.subscription.remarks = current.remarks
                it.subscription.applyProviderTitle(
                    SubscriptionNoticeParser.extractSubscriptionTitle(httpResponse) ?: parsedUsageInfo?.title)
                it.subscription.supportUrl = SubscriptionNoticeParser.extractSupportUrl(httpResponse)
                    ?: parsedUsageInfo?.supportUrl
                    ?: parsedUsageInfo?.webPageUrl
                it.subscription.usageInfo = parsedUsageInfo
                val parsedTraffic = SubscriptionNoticeParser.extractTrafficUsage(httpResponse, it.subscription.url)
                if (parsedTraffic != null) {
                    it.subscription.trafficTotalBytes = parsedTraffic.totalBytes
                    it.subscription.trafficUsedBytes = parsedTraffic.usedBytes
                    it.subscription.expirationEpochSeconds = parsedTraffic.expirationEpochSeconds
                    it.subscription.trafficTotalRequests = parsedTraffic.totalRequests
                    it.subscription.trafficUsedRequests = parsedTraffic.usedRequests
                } else {
                    val rawUserInfo = httpResponse.headers.entries
                        .firstOrNull { (name, _) -> name.equals("Subscription-Userinfo", ignoreCase = true) }
                        ?.value
                        ?.firstOrNull()
                        .orEmpty()
                    val userInfoKeys = rawUserInfo.split(';').mapNotNull { part ->
                        part.substringBefore('=', "").trim().lowercase().takeIf { it.isNotEmpty() }
                    }.toSet()
                    if (parsedUsageInfo != null && ("total" in userInfoKeys || "expire" in userInfoKeys)) {
                        it.subscription.trafficTotalBytes = if ("total" in userInfoKeys) parsedUsageInfo.total else -1L
                        it.subscription.trafficUsedBytes = if ("total" in userInfoKeys) parsedUsageInfo.used else -1L
                        it.subscription.expirationEpochSeconds = if ("expire" in userInfoKeys) parsedUsageInfo.expire else -1L
                        it.subscription.trafficTotalRequests = -1L
                        it.subscription.trafficUsedRequests = -1L
                    } else {
                        it.subscription.trafficTotalBytes = -1
                        it.subscription.trafficUsedBytes = -1
                        it.subscription.expirationEpochSeconds = -1
                        it.subscription.trafficTotalRequests = -1
                        it.subscription.trafficUsedRequests = -1
                    }
                }
                it.subscription.notice = SubscriptionNoticeParser.extract(httpResponse)
                // Keep a user-edited announcement until the next provider response.
                // Worker.dev keeps its existing custom-notice behavior.
                if (it.subscription.url.isNotBlank() &&
                    !SubscriptionNoticeParser.isWorkerSubscription(it.subscription.url)
                ) {
                    it.subscription.customNotice = null
                }
                MmkvManager.encodeSubscription(it.guid, it.subscription)
            }

            val count = parseConfigViaSub(configText, it.guid, false)
            if (count > 0) {
                // A successful update also refreshes the timestamp. The notice
                // was persisted above, including the case where it is cleared.
                val latest = MmkvManager.decodeSubscription(it.guid)
                    ?: return SubscriptionUpdateResult(failureCount = 1)
                if (latest.url != it.subscription.url) return SubscriptionUpdateResult(failureCount = 1)
                it.subscription.customRemarks = latest.customRemarks
                it.subscription.customNotice = latest.customNotice
                it.subscription.remarks = latest.remarks
                it.subscription.applyProviderTitle(it.subscription.providerRemarks)
                it.subscription.lastUpdated = System.currentTimeMillis()
                MmkvManager.encodeSubscription(it.guid, it.subscription)
                LogUtil.i(AppConfig.TAG, "Subscription updated: ${it.subscription.remarks}, $count configs")
                return SubscriptionUpdateResult(
                    configCount = count,
                    successCount = 1
                )
            } else {
                // Got response but no valid configs parsed
                return SubscriptionUpdateResult(failureCount = 1)
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to update config via subscription", e)
            return SubscriptionUpdateResult(failureCount = 1)
        }
    }

    /**
     * Removes invalid server configurations for a subscription.
     *
     * @param subId The subscription ID.
     */
    fun removeInvalidServer(subId: String) {
        val serverList = MmkvManager.decodeServerList(subId)
        val invalidServers = serverList.filter {
            val aff = MmkvManager.decodeServerAffiliationInfo(it)
            aff != null && isInvalidPingResult(
                MmkvManager.decodeServerConfig(it),
                aff.testDelayMillis,
            )
        }
        MmkvManager.removeServers(invalidServers, subId)
    }

    /**
     * Sorts servers by test results for a subscription.
     *
     * @param subId The subscription ID.
     */
    fun sortByTestResultsForSub(subId: String) {
        val serverList = MmkvManager.decodeServerList(subId)
        if (serverList.isEmpty()) return

        val sorted = serverList
            .map { guid ->
                val delay =
                    MmkvManager.decodeServerAffiliationInfo(guid)?.testDelayMillis ?: 0L
                guid to if (delay <= 0L) Long.MAX_VALUE else delay
            }
            .sortedBy { it.second }
            .map { it.first }
            .toMutableList()
        MmkvManager.encodeServerList(sorted, subId)
    }

    /**
     * Parses the configuration via a subscription.
     *
     * @param server The server string.
     * @param subid The subscription ID.
     * @param append Whether to append the configurations.
     * @return The number of configurations parsed.
     */
    private fun parseConfigViaSub(server: String?, subid: String, append: Boolean): Int {
        val decoded = Utils.decode(server)
        var count = parseBatchConfig(decoded, subid, append)
        if (count <= 0 && decoded != server) {
            count = parseCustomConfigServer(decoded, subid, append)
        }
        if (count <= 0) {
            count = parseBatchConfig(server, subid, append)
        }
        if (count <= 0) {
            count = parseCustomConfigServer(server, subid, append)
        }
        return count
    }

    /**
     * Imports a URL as a subscription.
     *
     * @param url The URL.
     * @return The number of subscriptions imported.
     */
    private fun importUrlAsSubscription(url: String): Int {
        val subscriptions = MmkvManager.decodeSubscriptions()
        subscriptions.forEach {
            if (it.subscription.url == url) {
                return 0
            }
        }
        val uri = URI(Utils.fixIllegalUrl(url))
        val subItem = SubscriptionItem()
        subItem.remarks = uri.fragment ?: "import sub"
        subItem.url = url
        MmkvManager.encodeSubscription("", subItem)
        return 1
    }

    /** Generates a description for the profile.
     *
     * @param profile The profile item.
     * @return The generated description.
     */
    fun generateDescription(profile: ProfileItem): String {
        // Hide xxx:xxx:***/xxx.xxx.xxx.***
        val server = profile.server
        val port = profile.serverPort
        if (server.isNullOrBlank() && port.isNullOrBlank()) return ""

        val addrPart = server?.let {
            if (it.contains(":"))
                it.split(":").take(2).joinToString(":", postfix = ":***")
            else
                it.split('.').dropLast(1).joinToString(".", postfix = ".***")
        } ?: ""

        return "$addrPart : ${port ?: ""}"
    }
}
