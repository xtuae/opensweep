package org.opensweep.tv.net

import java.io.ByteArrayOutputStream

/** Public resolvers the benchmark compares. */
data class DnsProvider(
    val name: String,
    val ip: String,
    /** Hostname for Android's "Private DNS" (DNS-over-TLS) setting, if the provider offers one. */
    val privateDnsHost: String?,
    val note: String,
)

val PUBLIC_DNS_PROVIDERS = listOf(
    DnsProvider("Cloudflare", "1.1.1.1", "one.one.one.one", "No filtering; privacy-focused."),
    DnsProvider("Google", "8.8.8.8", "dns.google", "No filtering; very widely used."),
    DnsProvider("Quad9", "9.9.9.9", "dns.quad9.net", "Blocks known malware and phishing domains."),
    DnsProvider("OpenDNS", "208.67.222.222", null, "Optional family filtering with a free account."),
    DnsProvider("AdGuard", "94.140.14.14", "dns.adguard-dns.com", "Blocks ads and trackers; may break some apps."),
)

/** Minimal DNS wire format (RFC 1035): just enough to send an A query and read the reply header. */
object DnsMessage {
    const val TYPE_A = 1
    const val CLASS_IN = 1

    fun buildQuery(id: Int, domain: String, type: Int = TYPE_A): ByteArray {
        require(id in 0..0xFFFF)
        val out = ByteArrayOutputStream()
        fun u16(v: Int) { out.write((v shr 8) and 0xFF); out.write(v and 0xFF) }
        u16(id)
        u16(0x0100)        // standard query, recursion desired
        u16(1); u16(0); u16(0); u16(0)   // QDCOUNT=1, AN/NS/AR=0
        for (label in domain.trimEnd('.').split('.')) {
            val bytes = label.toByteArray(Charsets.US_ASCII)
            require(bytes.size in 1..63) { "bad DNS label '$label'" }
            out.write(bytes.size)
            out.write(bytes)
        }
        out.write(0)
        u16(type)
        u16(CLASS_IN)
        return out.toByteArray()
    }

    data class Reply(val id: Int, val rcode: Int, val answerCount: Int, val truncated: Boolean) {
        /** NOERROR with at least one answer. */
        val ok: Boolean get() = rcode == 0 && answerCount > 0
    }

    /** Returns null if [data] is not a DNS response. */
    fun parseReply(data: ByteArray, length: Int = data.size): Reply? {
        if (length < 12) return null
        fun u16(i: Int) = ((data[i].toInt() and 0xFF) shl 8) or (data[i + 1].toInt() and 0xFF)
        val flags = u16(2)
        val isResponse = flags and 0x8000 != 0
        if (!isResponse) return null
        return Reply(
            id = u16(0),
            rcode = flags and 0x000F,
            answerCount = u16(6),
            truncated = flags and 0x0200 != 0,
        )
    }
}

/** Sends one UDP packet and waits for the reply. Abstracted so tests can fake the network. */
fun interface DnsTransport {
    /** @return the response bytes, or null on timeout / error. */
    suspend fun exchange(serverIp: String, query: ByteArray, timeoutMs: Int): ByteArray?
}

data class DnsServerResult(
    val name: String,
    val ip: String,
    val medianMs: Double?,
    val successes: Int,
    val attempts: Int,
    val isCurrent: Boolean = false,
) {
    val successRate: Double get() = if (attempts == 0) 0.0 else successes.toDouble() / attempts
    /** A server that failed half its lookups is not a real option, however fast the rest were. */
    val usable: Boolean get() = medianMs != null && successRate >= 0.5
}

class DnsBenchmark(
    private val transport: DnsTransport,
    private val nanoTime: () -> Long = System::nanoTime,
    private val timeoutMs: Int = 2000,
) {
    companion object {
        /** Popular names, so we time the resolver's normal (mostly cached) path. */
        val DEFAULT_DOMAINS = listOf(
            "google.com", "youtube.com", "netflix.com", "amazon.com",
            "wikipedia.org", "cloudflare.com", "apple.com", "spotify.com",
        )
    }

    data class Target(val name: String, val ip: String, val isCurrent: Boolean = false)

    /**
     * Queries every target for every domain, [rounds] times, interleaving servers so that a
     * brief network hiccup affects all of them equally. Results are ranked fastest first;
     * unusable servers go last.
     */
    suspend fun run(
        targets: List<Target>,
        domains: List<String> = DEFAULT_DOMAINS,
        rounds: Int = 2,
        onProgress: (done: Int, total: Int) -> Unit = { _, _ -> },
    ): List<DnsServerResult> {
        val times = targets.associate { it.ip to ArrayList<Double>() }
        val attempts = targets.associate { it.ip to intArrayOf(0) }
        val total = targets.size * domains.size * rounds
        var done = 0
        var nextId = 0x1234
        repeat(rounds) {
            for (domain in domains) {
                for (t in targets) {
                    val id = nextId++ and 0xFFFF
                    val query = DnsMessage.buildQuery(id, domain)
                    val start = nanoTime()
                    val reply = transport.exchange(t.ip, query, timeoutMs)
                    val elapsedMs = (nanoTime() - start) / 1e6
                    attempts.getValue(t.ip)[0]++
                    val parsed = reply?.let { DnsMessage.parseReply(it) }
                    if (parsed != null && parsed.id == id && parsed.rcode == 0) {
                        times.getValue(t.ip) += elapsedMs
                    }
                    onProgress(++done, total)
                }
            }
        }
        return rank(targets.map { t ->
            val ok = times.getValue(t.ip)
            DnsServerResult(
                name = t.name,
                ip = t.ip,
                medianMs = if (ok.isEmpty()) null else median(ok),
                successes = ok.size,
                attempts = attempts.getValue(t.ip)[0],
                isCurrent = t.isCurrent,
            )
        })
    }
}

fun rank(results: List<DnsServerResult>): List<DnsServerResult> =
    results.sortedWith(
        compareByDescending<DnsServerResult> { it.usable }
            .thenBy { it.medianMs ?: Double.MAX_VALUE }
            .thenByDescending { it.successRate },
    )

/** Plain-language advice from ranked results. */
fun dnsTips(ranked: List<DnsServerResult>, providers: List<DnsProvider> = PUBLIC_DNS_PROVIDERS): List<String> {
    val tips = ArrayList<String>()
    val best = ranked.firstOrNull { it.usable }
    if (best == null) {
        tips += "No DNS server answered. Check that the TV is online; some networks block outside DNS servers (port 53)."
        return tips
    }
    val bestMs = best.medianMs!!
    tips += "${best.name} (${best.ip}) was fastest at ${String.format(java.util.Locale.US, "%.0f", bestMs)} ms per lookup."

    val current = ranked.firstOrNull { it.isCurrent }
    if (current?.usable == true) {
        val diff = current.medianMs!! - bestMs
        tips += if (current === best || diff < 5) {
            "Your current DNS is already within a few ms of the fastest. No change needed."
        } else {
            "Switching from your current DNS could save about ${String.format(java.util.Locale.US, "%.0f", diff)} ms on each new site or app lookup. " +
                "Results are cached, so you'll mostly notice it when apps first load."
        }
    }

    val provider = providers.firstOrNull { it.ip == best.ip }
    if (provider != null && !best.isCurrent) {
        tips += "${provider.name}: ${provider.note}"
        tips += if (provider.privateDnsHost != null) {
            "To use it on this TV: Settings › Network & Internet › Private DNS (if your TV shows it), hostname ${provider.privateDnsHost}. " +
                "Otherwise set IP settings to Static and enter DNS ${provider.ip}."
        } else {
            "To use it on this TV: Settings › Network & Internet › your network › IP settings › Static, DNS ${provider.ip}."
        }
        tips += "Setting it on your router instead applies it to every device at home."
    }

    val failed = ranked.filter { !it.usable }
    if (failed.isNotEmpty()) {
        tips += failed.joinToString(", ") { it.name } +
            " did not answer reliably; your network may block or redirect outside DNS servers."
    }
    return tips
}
