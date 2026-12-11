package com.v2ray.ang.ui.server

import android.os.Bundle
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Scaffold
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringArrayResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.v2ray.ang.AppConfig.BUILTIN_OUTBOUND_TAGS
import com.v2ray.ang.AppConfig.TAG_PROXY
import com.v2ray.ang.R
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.enums.BalancerStrategyType
import com.v2ray.ang.enums.EConfigType
import com.v2ray.ang.extension.isNotNullEmpty
import com.v2ray.ang.extension.toast
import com.v2ray.ang.extension.toastSuccess
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.handler.SubscriptionProfileOverrides
import com.v2ray.ang.handler.SettingsManager
import com.v2ray.ang.ui.base.BaseComponentActivity
import com.v2ray.ang.ui.compose.AppTopBar
import com.v2ray.ang.ui.compose.DeleteConfirmDialog
import com.v2ray.ang.ui.compose.FormDropdownField
import com.v2ray.ang.ui.compose.FormTextField
import com.v2ray.ang.ui.compose.NavigationBarsSpacer
import com.v2ray.ang.ui.compose.SettingsSwitchItem

class ServerGroupActivity : BaseComponentActivity() {

    private val editGuid by lazy { intent.getStringExtra("guid").orEmpty() }
    private val isRunning by lazy {
        intent.getBooleanExtra("isRunning", false)
                && editGuid.isNotEmpty()
                && editGuid == MmkvManager.getSelectServer()
    }
    private val subscriptionId by lazy { intent.getStringExtra("subscriptionId") }
    private val subIds = mutableListOf<String>()
    private val subDisplay = mutableListOf<String>()
    private lateinit var fallbackSuggestions: List<String>

    private lateinit var initialRemarks: String
    private lateinit var initialFilter: String
    private var initialType: Int = 0
    private var initialSubIndex: Int = 0
    private var initialTestOutbounds: Boolean = false
    private lateinit var initialFallbackTag: String
    private var initialPsiphonEnabled: Boolean = false
    private var initialTorEnabled: Boolean = false
    private var initialTorBridgeMode: String = "auto"
    private var initialTorBridgeSources: String = "auto"
    private var initialTorBridgeLines: String = ""
    private var initialPsiphonRegion: String = "ANY"
    private var initialPsiphonMode: String = "auto"
    private var initialPsiphonCdnIps: String = ""
    private var initialPsiphonCdnSni: String = ""
    private var initialPsiphonCdnSets: String = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val config = MmkvManager.decodeServerConfig(editGuid)
        populateSubscriptionSpinner()
        fallbackSuggestions = (
                BUILTIN_OUTBOUND_TAGS + SettingsManager.getProfileRemarks(
                    excludeConfigTypes = setOf(EConfigType.CUSTOM, EConfigType.POLICYGROUP)
                )
                ).filter { it != TAG_PROXY }

        initialRemarks = config?.remarks ?: ""
        initialFilter = config?.policyGroupFilter ?: ""
        initialType = config?.policyGroupType?.toIntOrNull() ?: 0
        initialTestOutbounds = config == null || config.policyGroupTestOutbounds != false ||
                !BalancerStrategyType.from(config.policyGroupType).supportsObservatory
        initialFallbackTag = config?.policyGroupFallbackTag.orEmpty()
        initialPsiphonEnabled = config?.psiphonEnabled == true
        initialTorEnabled = config?.torEnabled == true
        initialTorBridgeMode = config?.torBridgeMode.orEmpty().ifBlank { "auto" }
        initialTorBridgeSources = config?.torBridgeSources.orEmpty().ifBlank { "auto" }
        initialTorBridgeLines = config?.torBridgeLines.orEmpty()
        initialPsiphonRegion = config?.psiphonRegion.orEmpty().ifBlank { "ANY" }
        initialPsiphonMode = config?.psiphonMode.orEmpty().ifBlank { "auto" }
        initialPsiphonCdnIps = config?.psiphonCdnIps.orEmpty()
        initialPsiphonCdnSni = config?.psiphonCdnSni.orEmpty()
        initialPsiphonCdnSets = config?.psiphonCdnSets.orEmpty()
        initialSubIndex = if (config != null) {
            subIds.indexOf(config.policyGroupSubscriptionId ?: "").let { if (it >= 0) it else 0 }
        } else if (subscriptionId.isNotNullEmpty()) {
            subIds.indexOf(subscriptionId).let { if (it >= 0) it else 0 }
        } else 0
    }

    @Composable
    override fun ScreenContent() {
        ServerGroupScreen(
            editGuid = editGuid,
            isRunning = isRunning,
            subDisplay = subDisplay,
            initialRemarks = initialRemarks,
            initialFilter = initialFilter,
            initialType = initialType,
            initialSubIndex = initialSubIndex,
            initialTestOutbounds = initialTestOutbounds,
            initialFallbackTag = initialFallbackTag,
            initialPsiphonEnabled = initialPsiphonEnabled,
            initialTorEnabled = initialTorEnabled,
            initialTorBridgeMode = initialTorBridgeMode,
            initialTorBridgeSources = initialTorBridgeSources,
            initialTorBridgeLines = initialTorBridgeLines,
            initialPsiphonRegion = initialPsiphonRegion,
            initialPsiphonMode = initialPsiphonMode,
            initialPsiphonCdnIps = initialPsiphonCdnIps,
            initialPsiphonCdnSni = initialPsiphonCdnSni,
            initialPsiphonCdnSets = initialPsiphonCdnSets,
            fallbackSuggestions = fallbackSuggestions,
            onBackClick = { finish() },
            onSave = { remarks, filter, typeIdx, subIdx, testOutbounds, fallbackTag, psiphonEnabled, torEnabled, bridgeMode, bridgeSources, bridgeLines, psiphonRegion, mode, ips, sni, sets ->
                saveServer(remarks, filter, typeIdx, subIdx, testOutbounds, fallbackTag, psiphonEnabled, torEnabled, bridgeMode, bridgeSources, bridgeLines, psiphonRegion, mode, ips, sni, sets)
            },
            onDelete = { deleteServer() }
        )
    }

    private fun saveServer(
        remarks: String,
        filter: String,
        typeIdx: Int,
        subIdx: Int,
        testOutbounds: Boolean,
        fallbackTag: String,
        psiphonEnabled: Boolean,
        torEnabled: Boolean,
        torBridgeMode: String,
        torBridgeSources: String,
        torBridgeLines: String,
        psiphonRegion: String,
        psiphonMode: String,
        psiphonCdnIps: String,
        psiphonCdnSni: String,
        psiphonCdnSets: String,
    ): Boolean {
        if (remarks.isBlank()) {
            toast(R.string.server_lab_remarks)
            return false
        }

        val config =
            MmkvManager.decodeServerConfig(editGuid)
                ?: ProfileItem.create(EConfigType.POLICYGROUP)
        val originalConfig = config.copy()

        config.remarks = remarks.trim()
        config.policyGroupFilter = filter.trim()
        config.policyGroupType = typeIdx.toString()
        config.policyGroupSubscriptionId =
            subIds.getOrNull(subIdx)
        config.policyGroupTestOutbounds = testOutbounds
        config.policyGroupFallbackTag = fallbackTag.trim().takeIf { it.isNotEmpty() }
        config.psiphonEnabled = psiphonEnabled
        config.torEnabled = torEnabled
        config.torBridgeMode = torBridgeMode.ifBlank { "auto" }.lowercase()
        config.torBridgeSources = torBridgeSources.ifBlank { "auto" }.lowercase()
        config.torBridgeLines = torBridgeLines.trim().ifBlank { null }
        config.psiphonRegion = psiphonRegion.ifBlank { "ANY" }.uppercase()
        config.psiphonMode = psiphonMode.ifBlank { "auto" }.lowercase()
        config.psiphonCdnIps = psiphonCdnIps.trim().ifBlank { null }
        config.psiphonCdnSni = psiphonCdnSni.trim().ifBlank { null }
        config.psiphonCdnSets = psiphonCdnSets.trim().ifBlank { null }

        if (
            config.subscriptionId.isEmpty() &&
            !subscriptionId.isNullOrEmpty()
        ) {
            config.subscriptionId = subscriptionId.orEmpty()
        }

        val typeDisplay =
            stringArrayPolicyGroupType()
                .getOrNull(typeIdx)
                .orEmpty()

        config.description = buildString {
            append(typeDisplay)
            append(" - ")
            append(subDisplay.getOrNull(subIdx).orEmpty())
            append(" - ")
            append(config.policyGroupFilter)
        }

        if (editGuid.isNotBlank() && config.subscriptionId.isNotBlank()) {
            SubscriptionProfileOverrides.save(editGuid, originalConfig, config)
        }

        val savedGuid = MmkvManager.encodeServerConfig(
            editGuid,
            config
        )

        toastSuccess(R.string.toast_success)

        ProfileEditorResult.run {
            finishSaved(
                guid = savedGuid,
                restartService = isRunning
            )
        }

        return true
    }

    private fun deleteServer(): Boolean {
        if (editGuid.isEmpty()) {
            return false
        }

        if (editGuid == MmkvManager.getSelectServer()) {
            toast(R.string.toast_action_not_allowed)
            return false
        }

        MmkvManager.removeServer(editGuid)

        ProfileEditorResult.run {
            finishDeleted(editGuid)
        }

        return true
    }

    private fun populateSubscriptionSpinner() {
        val subs = MmkvManager.decodeSubscriptions()
        subIds.clear()
        subDisplay.clear()
        subDisplay.add(getString(R.string.filter_config_all))
        subIds.add("")
        subs.forEach { sub ->
            val name = when {
                sub.subscription.remarks.isNotBlank() -> sub.subscription.remarks
                else -> sub.guid
            }
            subDisplay.add(name)
            subIds.add(sub.guid)
        }
    }

    private fun stringArrayPolicyGroupType(): Array<String> =
        resources.getStringArray(R.array.policy_group_type)
}

@Composable
fun ServerGroupScreen(
    editGuid: String,
    isRunning: Boolean,
    subDisplay: List<String>,
    initialRemarks: String,
    initialFilter: String,
    initialType: Int,
    initialSubIndex: Int,
    initialTestOutbounds: Boolean,
    initialFallbackTag: String,
    initialPsiphonEnabled: Boolean,
    initialTorEnabled: Boolean,
    initialTorBridgeMode: String,
    initialTorBridgeSources: String,
    initialTorBridgeLines: String,
    initialPsiphonRegion: String,
    initialPsiphonMode: String,
    initialPsiphonCdnIps: String,
    initialPsiphonCdnSni: String,
    initialPsiphonCdnSets: String,
    fallbackSuggestions: List<String>,
    onBackClick: () -> Unit,
    onSave: (String, String, Int, Int, Boolean, String, Boolean, Boolean, String, String, String, String, String, String, String, String) -> Boolean,
    onDelete: () -> Unit
) {
    val typeEntries = stringArrayResource(R.array.policy_group_type).toList()

    var remarks by rememberSaveable { mutableStateOf(initialRemarks) }
    var filter by rememberSaveable { mutableStateOf(initialFilter) }
    var typeValue by rememberSaveable { mutableStateOf(typeEntries.getOrNull(initialType).orEmpty()) }
    var subValue by rememberSaveable { mutableStateOf(subDisplay.getOrNull(initialSubIndex).orEmpty()) }
    var testOutbounds by rememberSaveable { mutableStateOf(initialTestOutbounds) }
    var fallbackTag by rememberSaveable { mutableStateOf(initialFallbackTag) }
    var psiphonEnabled by rememberSaveable { mutableStateOf(initialPsiphonEnabled) }
    var torEnabled by rememberSaveable { mutableStateOf(initialTorEnabled) }
    var torBridgeMode by rememberSaveable { mutableStateOf(initialTorBridgeMode) }
    var torBridgeSources by rememberSaveable { mutableStateOf(initialTorBridgeSources) }
    var torBridgeLines by rememberSaveable { mutableStateOf(initialTorBridgeLines) }
    var psiphonRegion by rememberSaveable { mutableStateOf(initialPsiphonRegion) }
    var psiphonMode by rememberSaveable { mutableStateOf(initialPsiphonMode) }
    var psiphonCdnIps by rememberSaveable { mutableStateOf(initialPsiphonCdnIps) }
    var psiphonCdnSni by rememberSaveable { mutableStateOf(initialPsiphonCdnSni) }
    var psiphonCdnSets by rememberSaveable { mutableStateOf(initialPsiphonCdnSets) }
    var showDeleteConfirm by rememberSaveable { mutableStateOf(false) }
    val showDelete = editGuid.isNotEmpty() && !isRunning
    val selectedType = typeEntries.indexOf(typeValue).coerceAtLeast(0).toString()
    val supportsObservatory = BalancerStrategyType.from(selectedType).supportsObservatory

    Scaffold(
        contentWindowInsets = WindowInsets(0),
        topBar = {
            AppTopBar(
                title = EConfigType.POLICYGROUP.toString(),
                onBackClick = onBackClick,
                actions = {
                    if (showDelete) {
                        IconButton(onClick = { showDeleteConfirm = true }) {
                            Icon(painterResource(R.drawable.ic_delete_24dp), contentDescription = stringResource(R.string.acc_delete))
                        }
                    }
                    IconButton(onClick = {
                        val typeIdx = typeEntries.indexOf(typeValue).coerceAtLeast(0)
                        val subIdx = subDisplay.indexOf(subValue).coerceAtLeast(0)
                        onSave(remarks, filter, typeIdx, subIdx, testOutbounds, fallbackTag, psiphonEnabled, torEnabled, torBridgeMode, torBridgeSources, torBridgeLines, psiphonRegion, psiphonMode, psiphonCdnIps, psiphonCdnSni, psiphonCdnSets)
                    }) {
                        Icon(painterResource(R.drawable.ic_fab_check), contentDescription = stringResource(R.string.acc_save))
                    }
                }
            )
        }
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .consumeWindowInsets(innerPadding)
                .imePadding()
                .padding(vertical = 8.dp)
                .verticalScroll(rememberScrollState())
        ) {
            FormTextField(stringResource(R.string.server_lab_remarks), remarks, { remarks = it })
            FormDropdownField(
                label = stringResource(R.string.title_policy_group_type),
                value = typeValue,
                options = typeEntries,
                onValueChange = { typeValue = it }
            )
            FormDropdownField(
                label = stringResource(R.string.title_policy_group_subscription_id),
                value = subValue,
                options = subDisplay,
                onValueChange = { subValue = it }
            )
            FormTextField(stringResource(R.string.title_policy_group_subscription_filter), filter, { filter = it })
            if (supportsObservatory) {
                SettingsSwitchItem(
                    title = stringResource(R.string.title_policy_group_test_outbounds),
                    checked = testOutbounds,
                    onCheckedChange = { testOutbounds = it }
                )
                if (testOutbounds) {
                    FormDropdownField(
                        label = stringResource(R.string.title_policy_group_fallback),
                        value = fallbackTag,
                        options = fallbackSuggestions,
                        onValueChange = { fallbackTag = it },
                        editable = true
                    )
                }
            }
            PsiphonEditorFields(
                enabled = psiphonEnabled,
                torEnabled = torEnabled,
                torBridgeMode = torBridgeMode,
                onTorBridgeModeChange = { torBridgeMode = it },
                torBridgeSources = torBridgeSources,
                onTorBridgeSourcesChange = { torBridgeSources = it },
                torBridgeLines = torBridgeLines,
                onTorBridgeLinesChange = { torBridgeLines = it },
                region = psiphonRegion,
                onEnabledChange = { psiphonEnabled = it; if (it) torEnabled = false },
                onTorEnabledChange = { torEnabled = it; if (it) psiphonEnabled = false },
                onRegionChange = { psiphonRegion = it },
                mode = psiphonMode,
                onModeChange = { psiphonMode = it },
                cdnIps = psiphonCdnIps,
                onCdnIpsChange = { psiphonCdnIps = it },
                cdnSni = psiphonCdnSni,
                onCdnSniChange = { psiphonCdnSni = it },
                cdnSets = psiphonCdnSets,
                onCdnSetsChange = { psiphonCdnSets = it },
            )
            NavigationBarsSpacer()
        }
    }

    if (showDeleteConfirm) {
        DeleteConfirmDialog(
            message = stringResource(R.string.confirm_delete_policy_group),
            onConfirm = onDelete,
            onDismiss = { showDeleteConfirm = false }
        )
    }
}
