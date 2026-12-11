package com.v2ray.ang.ui.main

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import com.v2ray.ang.R
import com.v2ray.ang.core.WarpPlusConfig
import com.v2ray.ang.core.WarpMasqueConfig
import com.v2ray.ang.core.WarpWireGuardConfig
import com.v2ray.ang.core.MasterDnsBridge
import com.v2ray.ang.core.SoarBridge
import com.v2ray.ang.core.DnsFullConfigCodec
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.extension.isComplexType
import com.v2ray.ang.ui.compose.AppDropdownMenuItems
import com.v2ray.ang.ui.compose.SelectListDialog

internal enum class ImportMenuAction(@StringRes val labelRes: Int, val action: MainAction?) {
    QRCode(R.string.menu_item_import_config_qrcode, MainAction.ImportQRcode),
    Clipboard(R.string.menu_item_import_config_clipboard, MainAction.ImportClipboard),
    LocalFile(R.string.menu_item_import_config_local, MainAction.ImportConfigLocal),
    PolicyGroup(R.string.menu_item_import_config_policy_group, MainAction.ImportManually(EConfigType.POLICYGROUP.value)),
    ProxyChain(R.string.menu_item_import_config_proxy_chain, MainAction.ImportManually(EConfigType.PROXYCHAIN.value)),
    Vmess(R.string.menu_item_import_config_manually_vmess, MainAction.ImportManually(EConfigType.VMESS.value)),
    Vless(R.string.menu_item_import_config_manually_vless, MainAction.ImportManually(EConfigType.VLESS.value)),
    Shadowsocks(R.string.menu_item_import_config_manually_ss, MainAction.ImportManually(EConfigType.SHADOWSOCKS.value)),
    Socks(R.string.menu_item_import_config_manually_socks, MainAction.ImportManually(EConfigType.SOCKS.value)),
    Http(R.string.menu_item_import_config_manually_http, MainAction.ImportManually(EConfigType.HTTP.value)),
    Trojan(R.string.menu_item_import_config_manually_trojan, MainAction.ImportManually(EConfigType.TROJAN.value)),
    WireGuard(R.string.menu_item_import_config_manually_wireguard, MainAction.ImportManually(EConfigType.WIREGUARD.value)),
    OpenVPN(R.string.menu_item_import_config_openvpn, MainAction.ImportOpenVPN),
    AmneziaWG(R.string.menu_item_import_config_amneziawg, MainAction.ImportAmneziaWG),
    Hysteria2(R.string.menu_item_import_config_manually_hysteria2, MainAction.ImportManually(EConfigType.HYSTERIA2.value)),
    Masque(R.string.pingng_import_masque, MainAction.ImportManually(EConfigType.MASQUE.value)),
    CustomOutbound(R.string.pingng_import_custom_outbound, MainAction.ImportManually(EConfigType.CUSTOM_OUTBOUND.value)),
    Warp(R.string.menu_item_add_warp, MainAction.AddWarpMasque),
    ServerLess(R.string.menu_item_import_config_serverless, MainAction.AddServerLess),
    MasterDns(R.string.menu_item_add_masterdns, MainAction.AddMasterDns),
    Soar(R.string.menu_item_add_soar, MainAction.AddSoar),
    Dnstt(R.string.menu_item_add_dnstt, MainAction.AddDnstt)
}

enum class MainMoreMenuAction(@StringRes val labelRes: Int) {
    RestartService(R.string.title_service_restart),
    DeleteAll(R.string.title_del_all_config),
    DeleteDuplicate(R.string.title_del_duplicate_config),
    DeleteInvalid(R.string.title_del_invalid_config),
    ExportAll(R.string.title_export_all),
    LocateSelected(R.string.title_locate_selected_config),
    SortByTestResults(R.string.title_sort_by_test_results),
    TestAll(R.string.title_ping_all_server),
    TestAllRealPing(R.string.title_real_ping_all_server),
    UpdateSubscriptions(R.string.title_sub_update),
    UpdateSubscriptionsMore(R.string.pingng_update_sub_more)
}

internal enum class ServerMenuAction(
    @StringRes val labelRes: Int,
    val isShareAction: Boolean,
    val supportsComplexProfiles: Boolean,
) {
    ShareQRCode(R.string.share_method_qrcode, isShareAction = true, supportsComplexProfiles = false),
    ShareClipboard(R.string.share_method_clipboard, isShareAction = true, supportsComplexProfiles = false),
    ShareFullContent(R.string.share_method_full_content, isShareAction = true, supportsComplexProfiles = true),
    ExportFullConfig(R.string.share_method_export_full_config, isShareAction = true, supportsComplexProfiles = true),
    Edit(R.string.action_edit, isShareAction = false, supportsComplexProfiles = true),
    Delete(R.string.action_delete, isShareAction = false, supportsComplexProfiles = true),
}

internal fun serverMenuActions(
    isComplexProfile: Boolean,
    includeManagementActions: Boolean,
    hasDedicatedProfileLink: Boolean = false,
    keepFullContentShare: Boolean = false,
    includeQRCodeShare: Boolean = true,
    isReadOnlyProfile: Boolean = false,
    includeFullConfigExport: Boolean = false,
): List<ServerMenuAction> = ServerMenuAction.entries.filter { action ->
    (includeManagementActions || action.isShareAction) &&
        (includeQRCodeShare || action != ServerMenuAction.ShareQRCode) &&
        !(isReadOnlyProfile && action == ServerMenuAction.Edit) &&
        (includeFullConfigExport || action != ServerMenuAction.ExportFullConfig) &&
        !(hasDedicatedProfileLink && !keepFullContentShare && action == ServerMenuAction.ShareFullContent) &&
        (!isComplexProfile || action.supportsComplexProfiles || hasDedicatedProfileLink)
}

@Composable
fun ImportMenuContent(onAction: (MainAction) -> Unit) {
    AppDropdownMenuItems(
        items = ImportMenuAction.entries,
        labelRes = { it.labelRes },
        onSelected = { item -> item.action?.let(onAction) }
    )
}

@Composable
fun MoreMenuContent(onSelected: (MainMoreMenuAction) -> Unit) = AppDropdownMenuItems(
    items = MainMoreMenuAction.entries,
    labelRes = { it.labelRes },
    onSelected = onSelected
)

@Composable
fun ShareMethodDialog(
    guid: String,
    profile: ProfileItem,
    more: Boolean,
    onDismiss: () -> Unit,
    onAction: (MainAction) -> Unit,
    onRemove: (String) -> Unit,
) {
    val menuActions = profileServerMenuActions(profile, more)
    SelectListDialog(
        options = menuActions,
        optionText = { stringResource(it.labelRes) },
        onSelected = { action ->
            onDismiss()
            when (action) {
                ServerMenuAction.ShareQRCode -> onAction(MainAction.ShareQRCode(guid))
                ServerMenuAction.ShareClipboard -> onAction(MainAction.ShareClipboard(guid))
                ServerMenuAction.ShareFullContent -> onAction(MainAction.ShareFullContent(guid))
                ServerMenuAction.ExportFullConfig -> onAction(MainAction.ExportFullConfig(guid))
                ServerMenuAction.Edit -> onAction(MainAction.EditServer(guid, profile))
                ServerMenuAction.Delete -> onRemove(guid)
            }
        },
        onDismiss = onDismiss
    )
}

internal fun profileServerMenuActions(profile: ProfileItem, more: Boolean): List<ServerMenuAction> {
    return serverMenuActions(
        isComplexProfile = profile.configType.isComplexType(),
        includeManagementActions = more,
        hasDedicatedProfileLink = MasterDnsBridge.isProfile(profile) || SoarBridge.isProfile(profile) ||
            profile.configType == EConfigType.OPENVPN ||
            profile.configType == EConfigType.WARP ||
            (profile.configType == EConfigType.PROXYCHAIN &&
                WarpPlusConfig.isDescription(profile.description)) ||
            WarpMasqueConfig.isDescription(profile.description) ||
            WarpWireGuardConfig.isProfile(profile),
        keepFullContentShare = profile.configType == EConfigType.OPENVPN,
        includeQRCodeShare = profile.configType != EConfigType.OPENVPN,
        isReadOnlyProfile = false,
        includeFullConfigExport = DnsFullConfigCodec.isExportableProfile(profile),
    )
}

internal fun ServerMenuAction.dispatch(guid: String, profile: ProfileItem, onAction: (MainAction) -> Unit, onRemove: (String, String) -> Unit) {
    when (this) {
        ServerMenuAction.ShareQRCode -> onAction(MainAction.ShareQRCode(guid))
        ServerMenuAction.ShareClipboard -> onAction(MainAction.ShareClipboard(guid))
        ServerMenuAction.ShareFullContent -> onAction(MainAction.ShareFullContent(guid))
        ServerMenuAction.ExportFullConfig -> onAction(MainAction.ExportFullConfig(guid))
        ServerMenuAction.Edit -> onAction(MainAction.EditServer(guid, profile))
        ServerMenuAction.Delete -> onRemove(guid, profile.remarks)
    }
}
