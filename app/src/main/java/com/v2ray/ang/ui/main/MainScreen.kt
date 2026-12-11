package com.v2ray.ang.ui.main

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Scaffold
import androidx.compose.material3.ScaffoldDefaults
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.v2ray.ang.R
import com.v2ray.ang.dto.PsiphonStatus
import com.v2ray.ang.dto.TorStatus
import com.v2ray.ang.dto.entities.ProfileItem
import com.v2ray.ang.core.AwgEndpointScanState
import com.v2ray.ang.core.MspManager
import com.v2ray.ang.ui.compose.QRCodeDialog
import com.v2ray.ang.extension.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import java.io.File

@Composable
fun MainScreen(
    mainViewModel: MainViewModel,
    onInstallAppUpdate: (File) -> Unit,
    onAction: (MainAction) -> Unit,
    onNavigate: (MainDestination) -> Unit,
) {
    val uiState by mainViewModel.uiState.collectAsStateWithLifecycle()
    val awgScan by AwgEndpointScanState.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val groups = uiState.groups
    val isLoading by mainViewModel.isLoading.collectAsStateWithLifecycle()
    val isRunning = uiState.isRunning || uiState.isStarting ||
        uiState.psiphonStates[uiState.selectedGuid] == PsiphonStatus.CONNECTING ||
        uiState.torStates[uiState.selectedGuid] == TorStatus.CONNECTING
    val displayText = mainViewModel.formatStatus(uiState.status)
    val selectedGuid = uiState.selectedGuid
    var mspScanSnapshot by remember(selectedGuid) { mutableStateOf<MspManager.ScanSnapshot?>(null) }
    val connectionTestResult = (uiState.status as? MainStatus.ConnectionTest)?.result
    val testResultMatchesSelection = connectionTestResult?.profileGuid.isNullOrBlank() ||
        connectionTestResult?.profileGuid == selectedGuid
    val countryCode = connectionTestResult?.countryCode?.takeIf { testResultMatchesSelection }
    val ipAddress = connectionTestResult?.ipAddress?.takeIf { testResultMatchesSelection }
    val doubleColumnDisplay = uiState.doubleColumnDisplay
    val confirmRemove = uiState.confirmRemove
    val shareQRCodeBitmap = uiState.shareQRCodeBitmap
    val appUpdate by mainViewModel.appUpdate.collectAsStateWithLifecycle()
    val appUpdateReminder by mainViewModel.appUpdateReminder.collectAsStateWithLifecycle()
    val appUpdateDownload by mainViewModel.appUpdateDownload.collectAsStateWithLifecycle()

    LaunchedEffect(selectedGuid) {
        val guid = selectedGuid
        if (guid.isNullOrBlank()) {
            mspScanSnapshot = null
            return@LaunchedEffect
        }
        while (true) {
            mspScanSnapshot = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                MspManager.scanSnapshotForProfile(context, guid)
            }
            kotlinx.coroutines.delay(350L)
        }
    }
    val mspScanStatus = mspScanSnapshot?.takeIf { it.running }?.let {
        stringResource(R.string.pingng_msp_bottom_scanning, it.scanned, it.total, it.found)
    }

    val drawerState = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    var showSearch by remember { mutableStateOf(false) }
    var searchQuery by remember { mutableStateOf("") }
    var showDelAllConfirm by remember { mutableStateOf(false) }
    var showDelDuplicateConfirm by remember { mutableStateOf(false) }
    var showDelInvalidConfirm by remember { mutableStateOf(false) }
    var showRemoveConfirm by rememberSaveable(stateSaver = ServerDeleteTarget.Saver) {
        mutableStateOf<ServerDeleteTarget?>(null)
    }
    var shareTarget by remember { mutableStateOf<Triple<String, ProfileItem, Boolean>?>(null) }
    val removeServer: (String) -> Unit = { guid ->
        if (confirmRemove) {
            val displayName = mainViewModel.serversForGroup(uiState.selectedGroupId).value
                .firstOrNull { it.guid == guid }?.profile?.remarks.orEmpty()
            showRemoveConfirm = ServerDeleteTarget(guid, displayName)
        } else {
            onAction(MainAction.RemoveServer(guid))
        }
    }

    val pagerState = rememberPagerState(
        initialPage = 0,
        pageCount = { groups.size.coerceAtLeast(1) }
    )
    val lazyListStates = remember { mutableStateMapOf<String, LazyListState>() }
    val lazyGridStates = remember { mutableStateMapOf<String, LazyGridState>() }

    var locateInProgress by remember { mutableStateOf(false) }

    LaunchedEffect(groups) {
        val validGroupIds = groups.map { it.id }.toSet()
        lazyListStates.keys.retainAll(validGroupIds)
        lazyGridStates.keys.retainAll(validGroupIds)
    }

    val latestDoubleColumnDisplay by rememberUpdatedState(doubleColumnDisplay)

    LaunchedEffect(groups, uiState.selectedGroupId) {
        if (groups.isEmpty()) return@LaunchedEffect
        val selectedIndex = groups.indexOfFirst { it.id == uiState.selectedGroupId }
            .takeIf { it >= 0 } ?: 0
        if (!pagerState.isScrollInProgress && pagerState.settledPage != selectedIndex) {
            pagerState.scrollToPage(selectedIndex)
        }
    }

    val latestGroups by rememberUpdatedState(groups)
    val latestLocateInProgress by rememberUpdatedState(locateInProgress)

    LaunchedEffect(pagerState) {
        snapshotFlow { pagerState.settledPage }
            .distinctUntilChanged()
            .collect { page ->
                val currentGroups = latestGroups
                if (!latestLocateInProgress && page in currentGroups.indices) {
                    onAction(MainAction.SelectGroup(currentGroups[page].id))
                }
            }
    }

    LaunchedEffect(uiState.scrollAfterSort) {
        if (uiState.scrollAfterSort > 0) {
            val group = uiState.selectedGroupId
            lazyGridStates[group]?.let { if (it.layoutInfo.totalItemsCount > 0) it.scrollToItem(0) }
            lazyListStates[group]?.let { if (it.layoutInfo.totalItemsCount > 0) it.scrollToItem(0) }
        }
    }

    LaunchedEffect(uiState.locateTarget) {
        val target = uiState.locateTarget ?: return@LaunchedEffect
        if (target.groupIndex !in 0 until pagerState.pageCount) {
            mainViewModel.onAction(MainAction.LocateHandled(target))
            return@LaunchedEffect
        }

        locateInProgress = true
        try {
            if (pagerState.settledPage != target.groupIndex) {
                pagerState.navigateToPageOptimized(
                    targetPage = target.groupIndex,
                    animateAdjacentPage = false
                )
            }
            onAction(MainAction.SelectGroup(target.groupId))

            repeat(10) {
                val ready = if (latestDoubleColumnDisplay) {
                    lazyGridStates[target.groupId] != null
                } else {
                    lazyListStates[target.groupId] != null
                }
                if (ready) return@repeat
                delay(16)
            }

            if (latestDoubleColumnDisplay) {
                lazyGridStates[target.groupId]?.let { gridState ->
                    gridState.scrollToItem(
                        index = target.itemPosition,
                        scrollOffset = -gridState.layoutInfo.viewportSize.height / 3
                    )
                }
            } else {
                lazyListStates[target.groupId]?.let { listState ->
                    listState.scrollToItem(
                        index = target.itemPosition,
                        scrollOffset = -listState.layoutInfo.viewportSize.height / 3
                    )
                }
            }
        } finally {
            delay(32)
            locateInProgress = false
            mainViewModel.onAction(MainAction.LocateHandled(target))
        }
    }

    MainDialogs(
        showDelAllConfirm = showDelAllConfirm,
        onDismissDelAll = { showDelAllConfirm = false },
        onConfirmDelAll = { showDelAllConfirm = false; onAction(MainAction.RemoveAllServers) },
        showDelDuplicateConfirm = showDelDuplicateConfirm,
        onDismissDelDuplicate = { showDelDuplicateConfirm = false },
        onConfirmDelDuplicate = { showDelDuplicateConfirm = false; onAction(MainAction.RemoveDuplicateServers) },
        showDelInvalidConfirm = showDelInvalidConfirm,
        onDismissDelInvalid = { showDelInvalidConfirm = false },
        onConfirmDelInvalid = { showDelInvalidConfirm = false; onAction(MainAction.RemoveInvalidServers) },
        showRemoveConfirm = showRemoveConfirm,
        onDismissRemove = { showRemoveConfirm = null },
        onConfirmRemove = { target ->
            showRemoveConfirm = null
            onAction(MainAction.RemoveServer(target.guid))
        }
    )

    if (shareTarget != null) {
        val (guid, profile, more) = shareTarget!!
        ShareMethodDialog(
            guid = guid,
            profile = profile,
            more = more,
            onDismiss = { shareTarget = null },
            onAction = onAction,
            onRemove = removeServer,
        )
    }
    if (shareQRCodeBitmap != null) {
        QRCodeDialog(
            bitmap = shareQRCodeBitmap,
            onDismiss = { onAction(MainAction.DismissQRCodeDialog) },
        )
    }
    AppUpdateDialog(
        result = appUpdate,
        downloadState = appUpdateDownload,
        onDismiss = { mainViewModel.dismissAppUpdate() },
        onDownload = { result -> mainViewModel.downloadAppUpdate(result) },
        onInstall = onInstallAppUpdate,
    )
    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = {
            MainDrawerContent(
                drawerState = drawerState,
                onNavigate = { route ->
                    scope.launch { drawerState.close() }
                    onNavigate(route)
                }
            )
        }
    ) {
        Box(Modifier.fillMaxSize()) {
        Scaffold(
            contentWindowInsets = ScaffoldDefaults.contentWindowInsets,
            topBar = {
                MainTopBar(
                    isLoading = isLoading,
                    showSearch = showSearch,
                    searchQuery = searchQuery,
                    onSearchQueryChange = { query: String ->
                        searchQuery = query
                        onAction(MainAction.Search(query))
                    },
                    onSearchClose = {
                        searchQuery = ""
                        onAction(MainAction.Search(""))
                        showSearch = false
                    },
                    onSearchToggle = { show: Boolean -> showSearch = show },
                    onMenuClick = { scope.launch { drawerState.open() } },
                    onAction = onAction,
                    onMoreMenuAction = { action ->
                        when (action) {
                            MainMoreMenuAction.RestartService -> onAction(MainAction.RestartService)
                            MainMoreMenuAction.DeleteAll -> showDelAllConfirm = true
                            MainMoreMenuAction.DeleteDuplicate -> showDelDuplicateConfirm = true
                            MainMoreMenuAction.DeleteInvalid -> showDelInvalidConfirm = true
                            MainMoreMenuAction.ExportAll -> onAction(MainAction.ExportAll)
                            MainMoreMenuAction.LocateSelected -> onAction(MainAction.LocateSelectedServer)
                            MainMoreMenuAction.SortByTestResults -> onAction(MainAction.SortByTestResults)
                            MainMoreMenuAction.TestAll -> onAction(MainAction.TestAllServers)
                            MainMoreMenuAction.TestAllRealPing -> onAction(MainAction.TestRealAllServers)
                            MainMoreMenuAction.UpdateSubscriptions -> onAction(MainAction.UpdateSubscriptions)
                            MainMoreMenuAction.UpdateSubscriptionsMore -> onAction(MainAction.UpdateSubscriptionsMore)
                        }
                    }
                )
            },
            floatingActionButton = {},
        ) { innerPadding ->
            val layoutDirection = LocalLayoutDirection.current

            if (groups.isNotEmpty()) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(innerPadding)
                ) {
                    if (groups.size > 1) {
                        GroupTabBar(
                            groups = groups,
                            onEditGroup = { onAction(MainAction.EditGroup(it)) },
                            onDeleteGroup = { onAction(MainAction.DeleteGroup(it)) },
                            selectedTabIndex = pagerState.currentPage.coerceIn(0, groups.lastIndex),
                            onTabClick = { targetIndex ->
                                scope.launch {
                                    pagerState.navigateToPageOptimized(
                                        targetPage = targetIndex,
                                        animateAdjacentPage = true
                                    )
                                }
                            }
                        )
                    }

                    HorizontalPager(
                        state = pagerState,
                        modifier = Modifier.fillMaxSize(),
                        userScrollEnabled = true,
                        beyondViewportPageCount = 1,
                        key = { page -> groups.getOrNull(page)?.id ?: "group-page-$page" }
                    ) { page ->
                        val group = groups.getOrNull(page) ?: return@HorizontalPager

                        key(group.id) {
                            val isDefaultGroup = isDefaultSubscriptionGroup(group.id)
                            GroupPagerPage(
                            groupId = group.id,
                            appUpdateReminder = appUpdateReminder,
                            appUpdateDownload = appUpdateDownload,
                            onDownloadAppUpdate = { result -> mainViewModel.downloadAppUpdate(result) },
                            onInstallAppUpdate = onInstallAppUpdate,
                            subscriptionRemarks = group.remarks,
                            notice = group.notice,
                            supportUrl = group.supportUrl,
                            trafficTotalBytes = group.trafficTotalBytes,
                            trafficUsedBytes = group.trafficUsedBytes,
                            expirationEpochSeconds = group.expirationEpochSeconds,
                            trafficPeriodDays = group.trafficPeriodDays,
                            trafficTotalRequests = group.trafficTotalRequests,
                            trafficUsedRequests = group.trafficUsedRequests,
                            usesLocalTrafficGraph = group.usesLocalTrafficGraph,
                            hasSubscriptionLink = group.hasSubscriptionLink,
                            isDefaultSubscription = isDefaultGroup,
                            isUpdatingSubscription = isLoading,
                            isTestingSubscription = group.id in uiState.testingGroupIds,
                            onUpdateSubscription = if (group.hasSubscriptionLink) {
                                { onAction(MainAction.UpdateSubscription(group.id)) }
                            } else {
                                null
                            },
                            onConfigureTrafficGraph = { limitBytes, periodDays ->
                                if (isDefaultGroup) {
                                    onAction(MainAction.ConfigureDefaultTrafficGraph(limitBytes, periodDays))
                                } else {
                                    onAction(
                                        MainAction.ConfigureSubscriptionTrafficGraph(
                                            group.id,
                                            limitBytes,
                                            periodDays,
                                        ),
                                    )
                                }
                            },
                            onResetTrafficGraph = {
                                if (isDefaultGroup) {
                                    onAction(MainAction.ResetDefaultTrafficGraph)
                                } else {
                                    onAction(MainAction.ResetSubscriptionTrafficGraph(group.id))
                                }
                            },
                            onTestSubscriptionRealDelay = if (canTestGroupRealDelay(
                                    hasSubscriptionLink = group.hasSubscriptionLink,
                                    isDefaultGroup = isDefaultGroup,
                                )
                            ) {
                                { onAction(MainAction.TestRealSubscription(group.id)) }
                            } else {
                                null
                            },
                            mainViewModel = mainViewModel,
                            selectedGuid = selectedGuid,
                            countryCode = countryCode,
                            ipAddress = ipAddress,
                            psiphonStates = uiState.psiphonStates,
                            torStates = uiState.torStates,
                            doubleColumnDisplay = doubleColumnDisplay,
                            calendarMode = uiState.calendarMode,
                            confirmRemove = confirmRemove,
                            searchQuery = searchQuery,
                            lazyListStates = lazyListStates,
                            lazyGridStates = lazyGridStates,
                            onSelectServer = { guid -> onAction(MainAction.SelectServer(guid)) },
                            onEditServer = { guid, profile -> onAction(MainAction.EditServer(guid, profile)) },
                            onShareServer = { guid, profile ->
                                shareTarget = Triple(guid, profile, false)
                            },
                            onMoreServer = { guid, profile ->
                                shareTarget = Triple(guid, profile, true)
                            },
                            onRemoveServer = removeServer,
                            contentPadding = PaddingValues(
                                start = 12.dp,
                                top = 0.dp,
                                end = 12.dp,
                                bottom = 104.dp
                            )
                            )
                        }
                    }
                }
            }
        }
        MainBottomBar(
            displayText = displayText,
            mspStatus = mspScanStatus,
            isRunning = isRunning,
            isConnected = uiState.isRunning,
            hasSelectedConfig = !selectedGuid.isNullOrBlank(),
            scanSteps = awgScan.takeIf { it.running }?.steps.orEmpty(),
            scanEndpoints = awgScan.takeIf { it.running }?.endpoints.orEmpty(),
            scanScannedCount = awgScan.takeIf { it.running }?.scannedCount ?: 0,
            scanTotalCount = awgScan.takeIf { it.running }?.totalCount ?: 0,
            onAction = onAction,
            modifier = Modifier.align(Alignment.BottomCenter),
        )
        }
    }
}
