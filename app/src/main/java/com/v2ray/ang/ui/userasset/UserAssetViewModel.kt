package com.v2ray.ang.ui.userasset

import android.app.Application
import androidx.lifecycle.viewModelScope
import com.v2ray.ang.AppConfig
import com.v2ray.ang.dto.UrlContentRequest
import com.v2ray.ang.dto.GitHubRelease
import com.v2ray.ang.util.JsonUtil
import com.v2ray.ang.util.HttpUtil.DownloadResult
import com.v2ray.ang.dto.entities.AssetUrlCache
import com.v2ray.ang.dto.entities.AssetUrlItem
import com.v2ray.ang.extension.concatUrl
import com.v2ray.ang.handler.MmkvManager
import com.v2ray.ang.ui.base.BaseViewModel
import com.v2ray.ang.util.HttpUtil
import com.v2ray.ang.util.LogUtil
import com.v2ray.ang.util.Utils
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import java.io.File

internal data class AssetFileMetadata(val length: Long, val lastModified: Long)

internal data class UserAssetUiState(
    val assets: List<AssetUrlCache> = emptyList(),
    val fileMetadata: Map<String, AssetFileMetadata> = emptyMap()
)

class UserAssetViewModel(application: Application) : BaseViewModel(application) {
    private val builtInGeoFiles = listOf(AppConfig.GEOSITE_DAT, AppConfig.GEOIP_DAT, AppConfig.GEOIP_ONLY_CN_PRIVATE_DAT)

    private val _uiState = MutableStateFlow(UserAssetUiState())
    internal val uiState: StateFlow<UserAssetUiState> = _uiState.asStateFlow()
    private var reloadJob: Job? = null

    fun reload(geoFilesSource: String, extDir: File): Job {
        reloadJob?.cancel()
        return viewModelScope.launch(Dispatchers.IO) {
            val snapshot = buildAssetList(MmkvManager.decodeAssetUrls(), geoFilesSource)
            val files = extDir.listFiles().orEmpty().associateBy { it.name }
            val metadata = snapshot.mapNotNull { asset ->
                files[asset.assetUrl.remarks]?.let { file ->
                    asset.guid to AssetFileMetadata(file.length(), file.lastModified())
                }
            }.toMap()
            ensureActive()
            _uiState.value = UserAssetUiState(snapshot, metadata)
        }.also { reloadJob = it }
    }

    internal fun buildAssetList(
        decodedAssets: List<AssetUrlCache>?,
        geoFilesSource: String
    ): List<AssetUrlCache> {
        val savedAssets = decodedAssets ?: emptyList()
        val builtInItems = builtInGeoFiles
            .filter { geoFile -> savedAssets.none { it.assetUrl.remarks == geoFile } }
            .map {
                AssetUrlCache(
                    Utils.getUuid(),
                    AssetUrlItem(
                        it,
                        String.format(AppConfig.GITHUB_DOWNLOAD_URL, geoFilesSource).concatUrl(it),
                        locked = true
                    )
                )
            }
        // Force update URL for geoip-only-cn-private.dat
        return (builtInItems + savedAssets).map { cache ->
            if (cache.assetUrl.remarks == AppConfig.GEOIP_ONLY_CN_PRIVATE_DAT) {
                cache.copy(
                    assetUrl = cache.assetUrl.copy(
                        url = AppConfig.GEOIP_ONLY_CN_PRIVATE_URL
                    )
                )
            } else {
                cache
            }
        }
    }

    fun downloadGeoFiles(
        extDir: File,
        httpPort: Int,
        proxyUsername: String? = null,
        proxyPassword: String? = null
    ): GeoDownloadResult {
        val snapshot = uiState.value.assets
        var successCount = 0
        val failures = mutableListOf<String>()

        val previous = mutableMapOf<String, GitHubRelease?>()
        val ports = if (httpPort == 0) listOf(0) else listOf(httpPort, 0)
        fun requests(url: String) = ports.map { port ->
            UrlContentRequest(url = url, timeout = 15000, httpPort = port,
                proxyUsername = proxyUsername, proxyPassword = proxyPassword)
        }
        snapshot.forEach { cache ->
            val item = cache.assetUrl
            val name = item.remarks
            var result = tryDownload(name, extDir, requests(item.url))
            if (result == DownloadResult.NotFound && item.locked == true) {
                val repo = item.url.removePrefix("https://github.com/").substringBefore("/releases/")
                if (repo.matches(Regex("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")) &&
                    item.url == String.format(AppConfig.GITHUB_DOWNLOAD_URL, repo).concatUrl(name)) {
                    if (repo !in previous) {
                        previous[repo] = requests("https://api.github.com/repos/$repo/releases?per_page=5")
                            .firstNotNullOfOrNull { req ->
                                val body = HttpUtil.getUrlContent(req) ?: return@firstNotNullOfOrNull null
                                JsonUtil.fromJsonSafe(body, Array<GitHubRelease>::class.java)
                            }?.filterNot { it.prerelease }?.getOrNull(1)
                    }
                    val url = previous[repo]?.assets?.firstOrNull { it.name == name }?.browserDownloadUrl
                    if (url != null && url.startsWith("https://github.com/$repo/releases/download/")) {
                        result = tryDownload(name, extDir, requests(url))
                    }
                }
            }
            if (result == DownloadResult.Success) successCount++ else failures.add(name)
        }
        return GeoDownloadResult(successCount, failures.size, failures)
    }

    private fun tryDownload(name: String, extDir: File, requests: List<UrlContentRequest>): DownloadResult {
        if (name.isBlank() || File(name).name != name || name in listOf(".", "..")) return DownloadResult.Failure
        var result = DownloadResult.Failure
        try {
            val temp = File.createTempFile("geo", ".tmp", extDir)
            try {
                for (request in requests) {
                    when (HttpUtil.downloadToFile(request, temp)) {
                        DownloadResult.Success -> return if (temp.length() > 0 && temp.renameTo(File(extDir, name)))
                            DownloadResult.Success else DownloadResult.Failure
                        DownloadResult.NotFound -> result = DownloadResult.NotFound
                        DownloadResult.Failure -> Unit
                    }
                }
            } finally {
                temp.delete()
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to download geo file: $name", e)
        }
        return result
    }

    data class GeoDownloadResult(
        val successCount: Int,
        val failureCount: Int,
        val failedAssets: List<String>
    )
}
