package com.v2ray.ang.util

import com.v2ray.ang.AppConfig
import com.v2ray.ang.AppConfig.LOOPBACK
import com.v2ray.ang.BuildConfig
import com.v2ray.ang.dto.UrlContentRequest
import com.v2ray.ang.dto.UrlContentResponse
import com.v2ray.ang.handler.HttpProxyClient
import com.v2ray.ang.handler.SettingsManager
import okhttp3.Credentials
import okhttp3.Call
import okhttp3.Callback
import okhttp3.Dns
import okhttp3.Headers
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.File
import java.io.IOException
import java.net.IDN
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MalformedURLException
import java.net.Proxy
import java.net.URI
import java.net.URL
import java.util.concurrent.CancellationException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlinx.coroutines.suspendCancellableCoroutine

object HttpUtil {

    /**
     * Converts the domain part of a URL string to its IDN (Punycode, ASCII Compatible Encoding) format.
     *
     * For example, a URL like "https://例子.中国/path" will be converted to "https://xn--fsqu00a.xn--fiqs8s/path".
     *
     * @param str The URL string to convert (can contain non-ASCII characters in the domain).
     * @return The URL string with the domain part converted to ASCII-compatible (Punycode) format.
     */
    fun toIdnUrl(str: String): String {
        val url = URL(str)
        val host = url.host
        val asciiHost = IDN.toASCII(url.host, IDN.ALLOW_UNASSIGNED)
        if (host != asciiHost) {
            return str.replace(host, asciiHost)
        } else {
            return str
        }
    }

    /**
     * Converts a Unicode domain name to its IDN (Punycode, ASCII Compatible Encoding) format.
     * If the input is an IP address or already an ASCII domain, returns the original string.
     *
     * @param domain The domain string to convert (can include non-ASCII internationalized characters).
     * @return The domain in ASCII-compatible (Punycode) format, or the original string if input is an IP or already ASCII.
     */
    fun toIdnDomain(domain: String): String {
        // Return as is if it's a pure IP address (IPv4 or IPv6)
        if (Utils.isPureIpAddress(domain)) {
            return domain
        }

        // Return as is if already ASCII (English domain or already punycode)
        if (domain.all { it.code < 128 }) {
            return domain
        }

        // Otherwise, convert to ASCII using IDN
        return IDN.toASCII(domain, IDN.ALLOW_UNASSIGNED)
    }

    /**
     * Resolves a hostname to an IP address, returns original input if it's already an IP
     *
     * @param host The hostname or IP address to resolve
     * @param ipv6Preferred Whether to prefer IPv6 addresses, defaults to false
     * @return The resolved IP address or the original input (if it's already an IP or resolution fails)
     */
    fun resolveHostToIP(host: String, ipv6Preferred: Boolean = false): List<String>? {
        try {
            // If it's already an IP address, return it as a list
            if (Utils.isPureIpAddress(host)) {
                return null
            }

            // Get all IP addresses
            val addresses = InetAddress.getAllByName(host)
            if (addresses.isEmpty()) {
                return null
            }

            // Sort addresses based on preference
            val sortedAddresses = if (ipv6Preferred) {
                addresses.sortedWith(compareByDescending { it is Inet6Address })
            } else {
                addresses.sortedWith(compareBy { it is Inet6Address })
            }

            val ipList = sortedAddresses.mapNotNull { it.hostAddress }

            LogUtil.i(AppConfig.TAG, "Resolved IPs for $host: ${ipList.joinToString()}")

            return ipList
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to resolve host to IP", e)
            return null
        }
    }


    /**
     * Retrieves the content of a URL as a string.
     *
     * @param url The URL to fetch content from.
     * @param timeout The timeout value in milliseconds.
     * @param httpPort The HTTP port to use.
     * @return The content of the URL as a string.
     */
    fun getUrlContent(request: UrlContentRequest): String? {
        val url = request.url ?: return null
        val client = buildOkHttpClient(request.timeout, request.httpPort, request.proxyUsername, request.proxyPassword, followRedirects = true)
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        if (request.httpPort != 0 && !request.proxyUsername.isNullOrBlank() && !request.proxyPassword.isNullOrBlank()) {
            requestBuilder.header("Proxy-Authorization", Credentials.basic(request.proxyUsername, request.proxyPassword))
        }
        try {
            client.newCall(requestBuilder.build()).execute().use { response ->
                if (!response.isSuccessful) {
                    LogUtil.w(AppConfig.TAG, "Failed to get URL content, code=${response.code}")
                    return null
                }
                return response.body?.string()
            }
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to get URL content", e)
        }
        return null
    }

    /** Retrieves URL content through the running local SOCKS inbound. */
    fun getUrlContentThroughSocks(request: UrlContentRequest, socksPort: Int): String? {
        val url = request.url ?: return null
        if (socksPort !in 1..65535) return null

        val client = OkHttpClient.Builder()
            .proxy(Proxy(Proxy.Type.SOCKS, InetSocketAddress(LOOPBACK, socksPort)))
            .connectTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .callTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(true)
            .followSslRedirects(true)
            .build()
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        applyEmbeddedBasicAuthHeader(url, requestBuilder)

        return try {
            client.newCall(requestBuilder.build()).execute().use { response ->
                if (!response.isSuccessful) {
                    LogUtil.w(AppConfig.TAG, "Failed to get URL content through SOCKS, code=${response.code}")
                    return null
                }
                response.body?.string()
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "SOCKS URL content probe failed: ${e.message}")
            null
        }
    }

    /** Measures a URL through the running local SOCKS inbound. */
    fun measureUrlDelayThroughSocks(request: UrlContentRequest, socksPort: Int): Long {
        val url = request.url ?: return -1L
        if (socksPort !in 1..65535) return -1L

        val client = OkHttpClient.Builder()
            .proxy(Proxy(Proxy.Type.SOCKS, InetSocketAddress(LOOPBACK, socksPort)))
            .connectTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .callTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(false)
            .followSslRedirects(false)
            .build()
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        applyEmbeddedBasicAuthHeader(url, requestBuilder)

        val startedAt = System.currentTimeMillis()
        return try {
            // Any HTTP response proves that the live tunnel completed the round-trip;
            // the probe URL need not return a 2xx status to measure its delay.
            client.newCall(requestBuilder.build()).execute().use { _ ->
                (System.currentTimeMillis() - startedAt).coerceAtLeast(0L)
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "Live SOCKS delay probe failed: ${e.message}")
            -1L
        }
    }

    /** Measures a URL through the Android app's normal network route, bypassing local proxies. */
    fun measureUrlDelayDirect(request: UrlContentRequest): Long {
        val url = request.url ?: return -1L
        val client = OkHttpClient.Builder()
            .proxy(Proxy.NO_PROXY)
            .connectTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .callTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(false)
            .followSslRedirects(false)
            .build()
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        applyEmbeddedBasicAuthHeader(url, requestBuilder)

        val startedAt = System.currentTimeMillis()
        return try {
            client.newCall(requestBuilder.build()).execute().use { _ ->
                (System.currentTimeMillis() - startedAt).coerceAtLeast(0L)
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "Direct tunnel delay probe failed: ${e.message}")
            -1L
        }
    }

    /** Retrieves response content through the Android app's normal network route. */
    fun getUrlContentDirect(request: UrlContentRequest): String? {
        val url = request.url ?: return null
        val client = OkHttpClient.Builder()
            .proxy(Proxy.NO_PROXY)
            .connectTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .callTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(true)
            .followSslRedirects(true)
            .build()
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        applyEmbeddedBasicAuthHeader(url, requestBuilder)

        return try {
            client.newCall(requestBuilder.build()).execute().use { response ->
                if (!response.isSuccessful) {
                    LogUtil.w(AppConfig.TAG, "Direct URL probe failed, code=${response.code}")
                    null
                } else {
                    response.body?.string()
                }
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "Direct URL probe failed: ${e.message}")
            null
        }
    }

    /** Retrieves response content directly while resolving hosts to IPv4 addresses only. */
    fun getUrlContentDirectIpv4(request: UrlContentRequest): String? {
        val url = request.url ?: return null
        val client = OkHttpClient.Builder()
            .proxy(Proxy.NO_PROXY)
            .dns(Dns { hostname ->
                InetAddress.getAllByName(hostname)
                    .filterIsInstance<Inet4Address>()
                    .takeIf { it.isNotEmpty() }
                    ?: throw java.net.UnknownHostException("No IPv4 address found for $hostname")
            })
            .connectTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .callTimeout(request.timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(true)
            .followSslRedirects(true)
            .build()
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        applyEmbeddedBasicAuthHeader(url, requestBuilder)

        return try {
            client.newCall(requestBuilder.build()).execute().use { response ->
                if (!response.isSuccessful) {
                    LogUtil.w(AppConfig.TAG, "Direct IPv4 URL probe failed, code=${response.code}")
                    null
                } else {
                    response.body?.string()
                }
            }
        } catch (e: Exception) {
            LogUtil.w(AppConfig.TAG, "Direct IPv4 URL probe failed: ${e.message}")
            null
        }
    }

    /**
     * Retrieves the content of a URL as a string with a custom User-Agent header.
     *
     * @param url The URL to fetch content from.
     * @param timeout The timeout value in milliseconds.
     * @param httpPort The HTTP port to use.
     * @return The content of the URL as a string.
     * @throws IOException If an I/O error occurs.
     */
    @Throws(IOException::class)
    fun getUrlContentWithUserAgent(
        request: UrlContentRequest,
        onResponseHeaders: ((Headers) -> Unit)? = null
    ): String {
        return getUrlContentWithUserAgentAndHeaders(request, onResponseHeaders).content
    }

    /**
     * Retrieves subscription content and preserves the final response headers.
     * Redirect responses are followed manually so metadata from the final provider
     * response is the metadata stored for the subscription.
     */
    @Throws(IOException::class)
    fun getUrlContentWithUserAgentAndHeaders(
        request: UrlContentRequest,
        onResponseHeaders: ((Headers) -> Unit)? = null
    ): UrlContentResponse {
        var currentUrl = request.url
        var redirects = 0
        val maxRedirects = 3
        val origin = request.url?.toHttpUrlOrNull() ?: throw IOException("Invalid subscription URL")

        while (redirects++ < maxRedirects) {
            if (currentUrl == null) continue
            val client = buildOkHttpClient(request.timeout, request.httpPort, request.proxyUsername, request.proxyPassword, followRedirects = false)
            val finalUserAgent = if (request.userAgent.isNullOrBlank()) {
                "PingNG/${BuildConfig.VERSION_NAME}"
            } else {
                request.userAgent
            }
            val requestBuilder = Request.Builder()
                .url(currentUrl)
                .get()
                .header("User-agent", finalUserAgent)
                .header("Connection", "close")

            val target = currentUrl.toHttpUrlOrNull() ?: throw IOException("Invalid redirect URL")
            if (target.scheme == origin.scheme && target.host == origin.host && target.port == origin.port) {
                applyEmbeddedBasicAuthHeader(currentUrl, requestBuilder)
                for ((key, value) in JsonUtil.parseHeadersToMap(request.requestHeaders)) {
                    try {
                        requestBuilder.header(key, value)
                    } catch (_: IllegalArgumentException) {
                    }
                }
            }

            if (request.httpPort != 0 && !request.proxyUsername.isNullOrBlank() && !request.proxyPassword.isNullOrBlank()) {
                requestBuilder.header("Proxy-Authorization", Credentials.basic(request.proxyUsername, request.proxyPassword))
            }

            client.newCall(requestBuilder.build()).execute().use { response ->
                when {
                    response.isRedirect -> {
                        val location = response.header("Location")
                        if (location.isNullOrEmpty()) {
                            throw IOException("Redirect location not found")
                        }
                        val next = target.resolve(location) ?: throw IOException("Failed to resolve redirect location")
                        if (target.isHttps && !next.isHttps) throw IOException("HTTPS to HTTP redirect is not allowed")
                        currentUrl = next.toString()
                        continue
                    }

                    response.isSuccessful -> {
                        onResponseHeaders?.invoke(response.headers)
                        return UrlContentResponse(
                            content = response.body?.string() ?: "",
                            headers = response.headers.toMultimap()
                        )
                    }

                    else -> {
                        throw IOException("Request failed with status code ${response.code}")
                    }
                }
            }
        }
        throw IOException("Too many redirects")
    }

    private fun applyEmbeddedBasicAuthHeader(rawUrl: String, requestBuilder: Request.Builder) {
        val parsed = runCatching { URL(rawUrl) }.getOrNull() ?: return
        parsed.userInfo?.let { userInfo ->
            val colon = userInfo.indexOf(':')
            val user = runCatching {
                Utils.decodeURIComponent(if (colon >= 0) userInfo.substring(0, colon) else userInfo)
            }.getOrDefault(if (colon >= 0) userInfo.substring(0, colon) else userInfo)
            val pass = runCatching {
                Utils.decodeURIComponent(if (colon >= 0) userInfo.substring(colon + 1) else "")
            }.getOrDefault(if (colon >= 0) userInfo.substring(colon + 1) else "")
            requestBuilder.header("Authorization", Credentials.basic(user, pass))
        }
    }

    private fun buildOkHttpClient(
        timeout: Int,
        httpPort: Int,
        proxyUsername: String?,
        proxyPassword: String?,
        followRedirects: Boolean
    ): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(timeout.toLong(), TimeUnit.MILLISECONDS)
            .readTimeout(timeout.toLong(), TimeUnit.MILLISECONDS)
            .followRedirects(followRedirects)
            .followSslRedirects(followRedirects)

        val externalProxy = if (httpPort == 0) SettingsManager.getConnectHttpProxy() else null
        val proxyAddress = when {
            httpPort != 0 -> InetSocketAddress(LOOPBACK, httpPort)
            externalProxy != null -> InetSocketAddress.createUnresolved(externalProxy.host, externalProxy.port)
            else -> null
        }
        if (httpPort != 0) {
            builder.proxy(Proxy(Proxy.Type.HTTP, proxyAddress!!))
            val authUsername = proxyUsername?.takeIf { it.isNotBlank() }
            if (authUsername != null) {
                builder.proxyAuthenticator { _, response ->
                    if (response.request.header("Proxy-Authorization") != null) {
                        null
                    } else {
                        response.request.newBuilder()
                            .header("Proxy-Authorization", Credentials.basic(authUsername, proxyPassword.orEmpty()))
                            .build()
                    }
                }
            }
        } else if (externalProxy != null) {
            HttpProxyClient.apply(builder, externalProxy)
        }

        return builder.build()
    }

    private fun resolveLocation(baseUrl: String, raw: String): String? {
        return try {
            val locUri = URI(raw)
            val baseUri = URI(baseUrl)
            val resolved = if (locUri.isAbsolute) locUri else baseUri.resolve(locUri)
            resolved.toURL().toString()
        } catch (_: Exception) {
            try {
                URL(raw).toString()
            } catch (_: MalformedURLException) {
                try {
                    URL(URL(baseUrl), raw).toString()
                } catch (_: MalformedURLException) {
                    null
                }
            }
        }
    }

    enum class DownloadResult { Success, NotFound, Failure }

    fun downloadToFile(
        request: UrlContentRequest,
        targetFile: File,
        onProgress: (downloadedBytes: Long, totalBytes: Long) -> Unit = { _, _ -> },
    ): DownloadResult {
        val url = request.url?.toHttpUrlOrNull() ?: return DownloadResult.Failure
        val client = buildOkHttpClient(request.timeout, request.httpPort, request.proxyUsername, request.proxyPassword, followRedirects = true)
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        if (request.httpPort != 0 && !request.proxyUsername.isNullOrBlank() && !request.proxyPassword.isNullOrBlank()) {
            requestBuilder.header("Proxy-Authorization", Credentials.basic(request.proxyUsername, request.proxyPassword))
        }

        return try {
            client.newCall(requestBuilder.build()).execute().use { response ->
                if (!response.isSuccessful) {
                    LogUtil.w(AppConfig.TAG, "Failed to download file, code=${response.code}")
                    return if (response.code == 404) DownloadResult.NotFound else DownloadResult.Failure
                }
                val body = response.body ?: return DownloadResult.Failure
                body.byteStream().use { input ->
                    targetFile.outputStream().buffered().use { output ->
                        val totalBytes = body.contentLength()
                        var downloadedBytes = 0L
                        var lastProgressAtNanos = 0L
                        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                        onProgress(0L, totalBytes)
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            output.write(buffer, 0, count)
                            downloadedBytes += count
                            val now = System.nanoTime()
                            if (downloadedBytes == totalBytes ||
                                now - lastProgressAtNanos >= 100_000_000L
                            ) {
                                onProgress(downloadedBytes, totalBytes)
                                lastProgressAtNanos = now
                            }
                        }
                        output.flush()
                        onProgress(downloadedBytes, totalBytes)
                    }
                }
                DownloadResult.Success
            }
        } catch (e: CancellationException) {
            targetFile.delete()
            throw e
        } catch (e: Exception) {
            LogUtil.e(AppConfig.TAG, "Failed to download file", e)
            DownloadResult.Failure
        }
    }

    /** Cancellable update download that reports bytes received while streaming to disk. */
    suspend fun downloadToFileCancellable(
        request: UrlContentRequest,
        targetFile: File,
        onProgress: (downloadedBytes: Long, totalBytes: Long) -> Unit,
    ): Boolean = suspendCancellableCoroutine { continuation ->
        val url = request.url
        if (url.isNullOrBlank()) {
            continuation.resume(false)
            return@suspendCancellableCoroutine
        }

        val client = buildOkHttpClient(
            request.timeout,
            request.httpPort,
            request.proxyUsername,
            request.proxyPassword,
            followRedirects = true,
        )
        val requestBuilder = Request.Builder()
            .url(url)
            .get()
            .header("Connection", "close")
        if (request.httpPort != 0 && !request.proxyUsername.isNullOrBlank() &&
            !request.proxyPassword.isNullOrBlank()
        ) {
            requestBuilder.header("Proxy-Authorization", Credentials.basic(request.proxyUsername, request.proxyPassword))
        }

        val call = client.newCall(requestBuilder.build())
        continuation.invokeOnCancellation {
            call.cancel()
            targetFile.delete()
        }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                LogUtil.w(AppConfig.TAG, "Failed to download file: ${e.message.orEmpty()}")
                if (continuation.isActive) continuation.resume(false)
            }

            override fun onResponse(call: Call, response: Response) {
                var downloadedSuccessfully = false
                try {
                    response.use { received ->
                        if (!received.isSuccessful) {
                            LogUtil.w(
                                AppConfig.TAG,
                                "Failed to download file, code=${received.code}, url=$url",
                            )
                            return@use
                        }
                        val body = received.body ?: return@use
                        body.byteStream().use { input ->
                            targetFile.outputStream().buffered().use { output ->
                                val totalBytes = body.contentLength()
                                var downloadedBytes = 0L
                                var lastProgressAtNanos = 0L
                                val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                                onProgress(0L, totalBytes)
                                while (true) {
                                    val count = input.read(buffer)
                                    if (count < 0) break
                                    output.write(buffer, 0, count)
                                    downloadedBytes += count
                                    val now = System.nanoTime()
                                    if (downloadedBytes == totalBytes ||
                                        now - lastProgressAtNanos >= 100_000_000L
                                    ) {
                                        onProgress(downloadedBytes, totalBytes)
                                        lastProgressAtNanos = now
                                    }
                                }
                                output.flush()
                                onProgress(downloadedBytes, totalBytes)
                            }
                        }
                        downloadedSuccessfully = targetFile.isFile && targetFile.length() > 0L
                    }
                    if (continuation.isActive) continuation.resume(downloadedSuccessfully)
                } catch (e: CancellationException) {
                    targetFile.delete()
                    continuation.cancel(e)
                } catch (e: Exception) {
                    targetFile.delete()
                    LogUtil.e(AppConfig.TAG, "Failed to download file: $url", e)
                    if (continuation.isActive) continuation.resume(false)
                }
            }
        })
    }
}
