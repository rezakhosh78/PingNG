package com.v2ray.ang.ui.server

import android.net.Uri
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.v2ray.ang.ui.compose.FormDropdownField
import com.v2ray.ang.ui.compose.FormTextField
import kotlinx.coroutines.*
import org.json.JSONObject

import androidx.compose.ui.draw.scale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.res.stringResource
import androidx.compose.foundation.text.selection.SelectionContainer
import com.v2ray.ang.ui.compose.AppTopBar
import com.v2ray.ang.ui.compose.verticalScrollbar
import androidx.compose.ui.res.painterResource
import com.v2ray.ang.core.PlusLists
import com.v2ray.ang.core.PlusRoute
import com.v2ray.ang.R

private val methods = "spoof-ClientHello spoof-sni spoof-sni-record spoof-get spoof-post spoof-ws spoof-masque spoof-tls spoof-name spoof-port hide-split hide-record hide-record-split hide-record-first hide-record-last hide-record3 hide-urgent hide-urgent-lead hide-urgent-white hide-disorder hide-mss hide-window hide-syn noise-ssh noise-sip noise-http noise-h2 noise-socks noise-appdata noise-stun noise-junk noise-custom plain".split(" ")
private val fingerprints = listOf("chrome","firefox","safari","ios","android","edge")

@Composable
private fun PlusSection(title: String, content: @Composable () -> Unit) {
    var expanded by rememberSaveable { mutableStateOf(title == "IPv4" || title == "SNI") }
    Surface(shape = MaterialTheme.shapes.medium, color = MaterialTheme.colorScheme.surfaceContainerLow,
        modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp)) {
        Column(Modifier.padding(bottom = if (expanded) 10.dp else 0.dp)) {
            Row(Modifier.fillMaxWidth().clickable { expanded = !expanded }.heightIn(min = 48.dp)
                .padding(horizontal = 16.dp),verticalAlignment = Alignment.CenterVertically) {
                Text(title,Modifier.weight(1f),style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.primary)
                Text(if (expanded) "−" else "+",style = MaterialTheme.typography.titleLarge)
            }
            if (expanded) content()
        }
    }
}

private fun tcpDetail(k: String, method: String): String? = when (k) {
    "lport" -> "1024–65535 · Default: Auto"
    "iface" -> "System interface · Default: Auto"
    "ttl" -> "1–255 · Default: Auto"
    "pause" -> "0–1000 ms · Default: 30 ms"
    "bytes" -> "1–65535 B · Default: " + if (method == "noise-custom") "Noise length" else "1200 B"
    "noise" -> "Text or 0x hex · Required, no default"
    "cut" -> "0–999999999 or named positions · Default: Auto"
    "lead" -> "1–20 B · Default: 3 B"
    "mss" -> "88–1460 B · Default: 150 B"
    else -> null
}

@Composable
private fun TcpHint(value: String) {
    Text(value,Modifier.padding(horizontal = 16.dp),style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun ListField(label: String, raw: String, ip: Boolean, change: (String) -> Unit) {
    var focused by remember { mutableStateOf(false) }
    val parsed = remember(raw) { PlusLists.parse(raw,ip) }
    val invalid = raw.isNotBlank() && (parsed.isEmpty() || parsed.any {
        if (ip) !PlusLists.validIp(it) else !PlusLists.validName(it)
    })

    Column(Modifier.padding(horizontal = 16.dp)) {
        Text(label,style = MaterialTheme.typography.labelLarge)
        OutlinedTextField(
            value = if (raw.isBlank() && !focused) {
                if (ip) "" else PlusRoute.DEFAULT_SNI
            } else raw,
            onValueChange = change,
            modifier = Modifier.fillMaxWidth().onFocusChanged { focused = it.isFocused },
            maxLines = 5,isError = invalid,
            textStyle = LocalTextStyle.current.copy(textDirection = TextDirection.Ltr),
            placeholder = {
                Text(if (ip) "Use profile address" else PlusRoute.DEFAULT_SNI,
                    color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.55f),
                    style = LocalTextStyle.current.copy(textDirection = TextDirection.Ltr))
            })
        if (invalid) {
            Text("Check $label",
                color = if (invalid) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr))
        }
    }
}

@Composable
fun PlusFields(state: ServerUiState) {
    var open by rememberSaveable { mutableStateOf(false) }
    val title = "SNI Spoofing Plus"
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)
        .padding(horizontal = 16.dp,vertical = 8.dp),verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).clickable { open = true }.heightIn(min = 48.dp),
            verticalArrangement = Arrangement.Center) {
            Text(title,style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Normal))
            Text("Custom SNI & uTLS",style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,maxLines = 1)
        }
        Switch(checked = state.plusEnabled,onCheckedChange = {
            state.plusEnabled = it
        },modifier = Modifier.scale(0.8f))
    }
    if (!open) return
    fun close() {
        state.plusJson = PlusRoute.normalize(state.plusJson, true)
        open = false
    }
    Dialog(onDismissRequest = { close() },properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val d = remember(state.plusJson) { runCatching { JSONObject(state.plusJson) }.getOrElse { JSONObject() } }
        fun put(k: String,v: Any) { state.plusJson = d.put(k,v).toString() }
        @Composable fun field(k: String,label: String,default: String = "",hint: String? = null) {
            var editing by remember(k) { mutableStateOf(false) }
            val raw = d.optString(k,default)
            val fallback = default.ifEmpty { hint.orEmpty() }
            FormTextField(label,if (!editing && raw.isBlank()) fallback else raw,{ put(k,it) },
                modifier = Modifier.onFocusChanged { editing = it.hasFocus },
                textDirection = TextDirection.Ltr,maxLines = 1,placeholder = hint,
                supportingText = tcpDetail(k,d.optString("method",PlusRoute.DEFAULT_METHOD)))
        }
        @Composable fun rotate(k: String,label: String) {
            if (k != "utls" && PlusLists.parse(d.optString(k),k == "ip").size < 2 && !d.optBoolean(k+"Rotate")) return
            val enabled = d.optBoolean(k+"Rotate", k == "utls")
            SettingsToggle(label,enabled) { put(k+"Rotate",it) }
            if (enabled) field(k+"Minutes","Interval (min)","5")
        }
        val scrollState = rememberScrollState()
        Scaffold(contentWindowInsets = WindowInsets(0),topBar = {
            AppTopBar(title = title,onBackClick = { close() },actions = {
                IconButton(onClick = { close() }) {
                    Icon(painterResource(R.drawable.ic_fab_check),stringResource(R.string.acc_save))
                }
            })
        }) { padding ->
            Column(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)
                .imePadding().verticalScroll(scrollState).verticalScrollbar(scrollState)
                .padding(bottom = 36.dp),verticalArrangement = Arrangement.spacedBy(8.dp)) {
                PlusSection("IPv4") {
                    ListField("IPv4 List",d.optString("ip"),true) { put("ip",it) }
                    rotate("ip","Rotate IP")
                    SettingsToggle("Healthy IP only",d.optBoolean("healthyIp")) { put("healthyIp",it) }
                }
                PlusSection("SNI") {
                    ListField("SNI List",d.optString("sni",PlusRoute.DEFAULT_SNI),false) { put("sni",it) }

                    rotate("sni","Rotate SNI")
                    SettingsToggle("Healthy SNI only",d.optBoolean("healthy")) {
                        if (it && d.optString("method") !in methods.take(3)) d.put("method",methods.first())
                        put("healthy",it)
                    }
                }
                PlusSection("uTLS · " + d.optString("utls","chrome, firefox").ifBlank { "Profile" }) {
                    val selected = d.optString("utls", "chrome, firefox").lowercase().split(Regex("[,،\\s]+")).filter { it in fingerprints }.distinct()
                    if (selected.isEmpty()) TcpHint("uTLS · Use profile fingerprint")
                    fingerprints.chunked(3).forEach { pair ->
                        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp),horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            pair.forEach { name ->
                                val index = selected.indexOf(name)
                                FilterChip(selected = index >= 0,modifier = Modifier.weight(1f),onClick = {
                                    val next = if (index >= 0) selected - name else selected + name
                                    if (next.size < 2) d.put("utlsRotate",false)
                                    put("utls",next.joinToString(", "))
                                },label = {
                                    val display = if (name == "ios") "iOS" else name.replaceFirstChar { it.uppercase() }
                                    Text(if (index < 0) display else "${index+1} $display", style = MaterialTheme.typography.labelSmall)
                                })
                            }
                        }
                    }
                    if (selected.size > 1) {
                        rotate("utls","Rotate uTLS")
                    }
                }
                PlusSection("TCP · " + d.optString("method",PlusRoute.DEFAULT_METHOD)) {
                    val method = d.optString("method",PlusRoute.DEFAULT_METHOD)
                    FormDropdownField("Method",method,if (d.optBoolean("healthy")) methods.take(3) else methods,{ put("method",it) })
                    field("lport","Local TCP port",hint = "Auto")
                    field("iface","Interface",hint = "Auto")
                    if (method.startsWith("spoof-") || method.startsWith("noise-")) {
                        val drop = d.optString("drop","ttl")
                        FormDropdownField("Drop",drop,listOf("ttl","md5","noop","PostTTLBreak_Method1","PostTTLBreak_Method2"),{ put("drop",it) })

                        if (drop in listOf("ttl","PostTTLBreak_Method2")) field("ttl","TTL",hint = "Auto")
                        val adaptive = d.optBoolean("adaptiveSend",true)
                        SettingsToggle("Adaptive timing",adaptive) { put("adaptiveSend",it) }
                        if (adaptive) TcpHint("Auto · 5–500 ms")
                        else field("pause","Pause (ms)","30")
                        if (method.startsWith("noise-") || method in listOf("spoof-get","spoof-post","spoof-ws","spoof-masque","spoof-tls"))
                            field("bytes","Packet size (bytes)",if (method=="noise-custom") "" else "1200", "Auto")
                        if (method == "noise-custom") field("noise","Custom noise")
                    }
                    if (method in listOf("hide-split","hide-record","hide-record-split","hide-urgent","hide-disorder"))
                        field("cut","Cut positions",hint = "Auto")
                    if (method == "hide-urgent-lead") field("lead","Urgent lead","3")
                    if (method == "hide-mss") field("mss","MSS","150")
                }
                PlusSection("Logs") { PlusLogPanel(d.optBoolean("quiet")) { put("quiet",it) } }
            }
        }
    }
}

@Composable
private fun PlusLogPanel(quiet: Boolean, setQuiet: (Boolean) -> Unit) {
    val context = LocalContext.current
    val uri = remember { Uri.parse("content://"+context.packageName+".pluslogs") }
    val actions = remember { kotlinx.coroutines.channels.Channel<String>(8) }
    var data by remember { mutableStateOf("0") }
    LaunchedEffect(uri) {
        var action = "read"
        while (isActive) {
            data = withContext(Dispatchers.IO) {
                runCatching { context.contentResolver.call(uri,action,null,null)?.getString("data") }.getOrNull()
                    ?: "0Log service unavailable"
            }
            action = withTimeoutOrNull(1200L) { actions.receive() } ?: "read"
        }
    }
    val logs = data.drop(1)
    SettingsToggle("Record logs",data.startsWith("1")) { actions.trySend(if (it) "on" else "off") }
    SettingsToggle("Important events only",quiet,setQuiet)
    Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp),horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(enabled = logs.isNotEmpty(),onClick = {
            val manager = context.getSystemService(android.content.ClipboardManager::class.java)
            manager?.setPrimaryClip(android.content.ClipData.newPlainText("SNI Spoofing Plus",logs))
        }) { Text("Copy logs") }
        TextButton(enabled = logs.isNotEmpty(),onClick = { actions.trySend("clear") }) { Text("Clear") }
    }
    SelectionContainer {
        Text(logs.ifBlank { "No events" },Modifier.padding(horizontal = 16.dp).fillMaxWidth().heightIn(max = 300.dp).verticalScroll(rememberScrollState()),
            style = MaterialTheme.typography.bodySmall.copy(textDirection = TextDirection.Ltr))
    }
}
