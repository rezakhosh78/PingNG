package com.v2ray.ang.core

object PlusLists {
    private val separators = Regex("""[\s\p{Z},،，;؛|/\\،]+""")
    private val suffix = Regex("""\.(?:online|store|info|site|tech|dev|app|net|org|com|biz|xyz|edu|gov|mil|pro|shop|live|me|io|ir|uk|de|us|ru|fr|cn|in|ai|tv|tr|eu|co)(?=[a-z0-9-]+\.)""")
    private val label = Regex("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
    fun validName(name: String) = name.length in 1..253 && name.split('.').all(label::matches)
    private fun octet(s: String) = s.length in 1..3 && (s.length == 1 || s.first() != '0') &&
        s.all { it in '0'..'9' } && (s.toIntOrNull() ?: 256) <= 255
    fun validIp(ip: String) = ip.split('.').let { it.size == 4 && it.all(::octet) }

    private fun addresses(raw: String): List<String> {
        val parts = raw.split('.')
        if (parts.size < 7 || parts.size % 3 != 1) return listOf(raw)
        val out = mutableListOf<String>()
        var first = parts.first()
        for (i in 3..parts.lastIndex step 3) {
            val edge = parts[i]
            val cut = if (i == parts.lastIndex) edge.length else {
                if (edge.length !in 2..6) return listOf(raw)
                (1 until edge.length).filter { octet(edge.take(it)) && octet(edge.drop(it)) }
                    .maxByOrNull {
                        val next = edge.drop(it)
                        when {
                            next == first -> 4
                            next == parts[i+1] -> 3
                            next in listOf("192","172","10","127") -> 2
                            else -> 0
                        }
                    } ?: return listOf(raw)
            }
            val ip = listOf(first,parts[i-2],parts[i-1],edge.take(cut)).joinToString(".")
            if (!validIp(ip)) return listOf(raw)
            out.add(ip)
            first = edge.drop(cut)
        }
        return out
    }

    fun parse(text: String, ip: Boolean): List<String> {
        val clean = text.lowercase().replace(Regex("""https?://([^/\s,،]+)/[^\s,،]*""")," $1 ").replace("https://"," ").replace("http://"," ")
            .replace('。','.').replace('٫','.').map { it.digitToIntOrNull()?.digitToChar() ?: it }.joinToString("")
        return separators.split(clean).filter(String::isNotBlank).flatMap { word ->
            val token = word.trim('[',']','(',')','"',39.toChar(),'.').substringBefore(':')
            if (ip) addresses(token) else suffix.replace(token) {
                val left = token.substring(0,it.range.first).substringAfterLast('.')
                if (left in listOf("www","mail","api","cdn","ns","m","ftp","static")) it.value
                else it.value + " "
            }.split(' ')
        }.filter(String::isNotEmpty).distinct()
    }
}
