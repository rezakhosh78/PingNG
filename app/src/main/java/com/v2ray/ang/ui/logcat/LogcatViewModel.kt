package com.v2ray.ang.ui.logcat

import android.app.Application
import com.v2ray.ang.AppConfig
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.R
import com.v2ray.ang.core.PingNgDiagnostics
import com.v2ray.ang.core.MasterDnsBridge
import com.v2ray.ang.core.SoarBridge
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.ui.base.BaseViewModel
import com.v2ray.ang.util.LogUtil
import com.v2ray.ang.util.Utils
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.IOException

class LogcatViewModel(application: Application) : BaseViewModel(application) {
    private val logsetsAll: MutableList<String> = mutableListOf()
    private var currentFilter: String = ""

    private val _filteredLogs = MutableStateFlow<List<String>>(emptyList())
    val filteredLogs: StateFlow<List<String>> = _filteredLogs.asStateFlow()

    init {
        loadLogcat()
    }

    fun loadLogcat() {
        launchLoading {
            try {
                val command = arrayOf("logcat", "-d", "-v", "threadtime")
                val process = ProcessBuilder(*command).redirectErrorStream(true).start()
                val runtimeLogs = process.inputStream.bufferedReader().use { it.readLines() }.reversed()
                if (process.waitFor() != 0) throw IOException("Logcat read failed")
                val persistentLogs = PingNgDiagnostics.snapshot().asReversed()

                logsetsAll.clear()
                logsetsAll.add("===== PingNG persistent diagnostics · ${BuildConfig.VERSION_NAME} =====")
                logsetsAll.addAll(persistentLogs)
                val selectedGuid = MmkvManager.getSelectServer().orEmpty()
                val selectedProfile = MmkvManager.decodeServerConfig(selectedGuid)
                if (selectedGuid.isNotBlank() && selectedProfile != null &&
                    MasterDnsBridge.isProfile(selectedProfile)) {
                    logsetsAll.add("===== ${selectedProfile.description} tunnel and SSH log =====")
                    logsetsAll.addAll(MasterDnsBridge.readLog(app, selectedGuid,
                        selectedProfile.description.orEmpty()).lineSequence().toList())
                }
                if (selectedGuid.isNotBlank() && selectedProfile != null && SoarBridge.isProfile(selectedProfile)) {
                    logsetsAll.add("===== SoarDNS tunnel log =====")
                    logsetsAll.addAll(SoarBridge.readLog(app, selectedGuid).lineSequence().toList())
                }
                logsetsAll.add("===== Android runtime log =====")
                logsetsAll.addAll(runtimeLogs)
                applyFilter()
            } catch (e: IOException) {
                LogUtil.e(AppConfig.TAG, "Failed to get logcat", e)
            }
        }
    }

    fun copyLogcat() {
        val all = filteredLogs.value.joinToString("\n")
        Utils.setClipboard(app, all)
        toast(R.string.toast_success)
    }

    fun clearLogcat() {
        try {
            val lst = LinkedHashSet<String>()
            lst.add("logcat")
            lst.add("-c")
            val process = Runtime.getRuntime().exec(lst.toTypedArray())
            if (process.waitFor() != 0) throw IOException("Logcat clear failed")
            PingNgDiagnostics.clear()

            logsetsAll.clear()
            _filteredLogs.value = emptyList()
        } catch (e: IOException) {
            LogUtil.e(AppConfig.TAG, "Failed to clear logcat", e)
        }
    }

    fun filter(content: String?) {
        currentFilter = content?.trim() ?: ""
        applyFilter()
    }

    private fun applyFilter() {
        _filteredLogs.value = if (currentFilter.isEmpty()) {
            logsetsAll.toList()
        } else {
            logsetsAll.filter { it.contains(currentFilter) }
        }
    }
}
