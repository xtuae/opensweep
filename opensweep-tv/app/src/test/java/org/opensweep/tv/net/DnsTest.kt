package org.opensweep.tv.net

import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class DnsTest {

    @Test fun buildsRfc1035Query() {
        val q = DnsMessage.buildQuery(0xABCD, "example.com")
        val expected = byteArrayOf(
            0xAB.toByte(), 0xCD.toByte(),     // id
            0x01, 0x00,                       // RD
            0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            7, 'e'.code.toByte(), 'x'.code.toByte(), 'a'.code.toByte(), 'm'.code.toByte(),
            'p'.code.toByte(), 'l'.code.toByte(), 'e'.code.toByte(),
            3, 'c'.code.toByte(), 'o'.code.toByte(), 'm'.code.toByte(),
            0,
            0x00, 0x01,                       // A
            0x00, 0x01,                       // IN
        )
        assertArrayEquals(expected, q)
        // A trailing dot means the same name.
        assertArrayEquals(q, DnsMessage.buildQuery(0xABCD, "example.com."))
    }

    @Test fun rejectsBadNames() {
        assertThrows(IllegalArgumentException::class.java) { DnsMessage.buildQuery(1, "a..b") }
        assertThrows(IllegalArgumentException::class.java) { DnsMessage.buildQuery(1, "x".repeat(64) + ".com") }
        assertThrows(IllegalArgumentException::class.java) { DnsMessage.buildQuery(0x10000, "a.com") }
    }

    @Test fun parsesReplyHeader() {
        val reply = fakeReply(id = 0x1234, rcode = 0, answers = 2)
        val r = DnsMessage.parseReply(reply)!!
        assertEquals(0x1234, r.id)
        assertEquals(0, r.rcode)
        assertEquals(2, r.answerCount)
        assertFalse(r.truncated)
        assertTrue(r.ok)

        val nx = DnsMessage.parseReply(fakeReply(id = 1, rcode = 3, answers = 0))!!
        assertEquals(3, nx.rcode)
        assertFalse(nx.ok)
    }

    @Test fun rejectsNonReplies() {
        assertNull(DnsMessage.parseReply(ByteArray(5)))
        // A query (QR bit clear) is not a reply.
        assertNull(DnsMessage.parseReply(DnsMessage.buildQuery(7, "a.com")))
    }

    @Test fun benchmarkRanksByMedianAndPutsUnreliableServersLast() = runTest {
        // Fake clock + fake network: each server "takes" a fixed time.
        var now = 0L
        val latencyMs = mapOf("1.1.1.1" to 12L, "8.8.8.8" to 20L, "9.9.9.9" to 5L, "10.0.0.1" to 30L)
        val transport = DnsTransport { ip, query, _ ->
            now += latencyMs.getValue(ip) * 1_000_000
            if (ip == "9.9.9.9") null   // fastest-looking server never answers
            else fakeReplyFor(query)
        }
        val bench = DnsBenchmark(transport, nanoTime = { now })
        var progress = 0
        val results = bench.run(
            targets = listOf(
                DnsBenchmark.Target("Google", "8.8.8.8"),
                DnsBenchmark.Target("Quad9", "9.9.9.9"),
                DnsBenchmark.Target("Cloudflare", "1.1.1.1"),
                DnsBenchmark.Target("Current", "10.0.0.1", isCurrent = true),
            ),
            domains = listOf("a.com", "b.com"),
            rounds = 3,
            onProgress = { done, total -> progress = done; assertEquals(24, total) },
        )
        assertEquals(24, progress)
        assertEquals(listOf("Cloudflare", "Google", "Current", "Quad9"), results.map { it.name })
        assertEquals(12.0, results[0].medianMs!!, 1e-9)
        assertEquals(6, results[0].successes)
        assertEquals(6, results[0].attempts)
        assertNull(results.last().medianMs)
        assertFalse(results.last().usable)
    }

    @Test fun benchmarkIgnoresRepliesWithWrongIdOrErrors() = runTest {
        val transport = DnsTransport { ip, query, _ ->
            val id = ((query[0].toInt() and 0xFF) shl 8) or (query[1].toInt() and 0xFF)
            when (ip) {
                "1.1.1.1" -> fakeReply(id = (id + 1) and 0xFFFF, rcode = 0, answers = 1)  // spoofed/mismatched
                "8.8.8.8" -> fakeReply(id = id, rcode = 2, answers = 0)                   // SERVFAIL
                else -> fakeReply(id = id, rcode = 0, answers = 1)
            }
        }
        val results = DnsBenchmark(transport).run(
            listOf(
                DnsBenchmark.Target("A", "1.1.1.1"),
                DnsBenchmark.Target("B", "8.8.8.8"),
                DnsBenchmark.Target("C", "9.9.9.9"),
            ),
            domains = listOf("x.com"),
            rounds = 2,
        )
        assertEquals("C", results.first().name)
        assertEquals(0, results.first { it.name == "A" }.successes)
        assertEquals(0, results.first { it.name == "B" }.successes)
    }

    @Test fun tipsRecommendFastestProviderWithPrivateDnsHost() {
        val ranked = rank(
            listOf(
                DnsServerResult("Current", "192.168.1.1", 40.0, 10, 10, isCurrent = true),
                DnsServerResult("Cloudflare", "1.1.1.1", 11.0, 10, 10),
                DnsServerResult("Google", "8.8.8.8", 18.0, 10, 10),
                DnsServerResult("AdGuard", "94.140.14.14", null, 0, 10),
            ),
        )
        val tips = dnsTips(ranked)
        assertTrue(tips[0], tips[0].startsWith("Cloudflare (1.1.1.1) was fastest at 11 ms"))
        assertTrue(tips.any { it.contains("save about 29 ms") })
        assertTrue(tips.any { it.contains("one.one.one.one") })
        assertTrue(tips.any { it.startsWith("AdGuard did not answer") })
    }

    @Test fun tipsSayNoChangeWhenCurrentIsClose() {
        val ranked = rank(
            listOf(
                DnsServerResult("Current", "192.168.1.1", 13.0, 10, 10, isCurrent = true),
                DnsServerResult("Cloudflare", "1.1.1.1", 11.0, 10, 10),
            ),
        )
        assertTrue(dnsTips(ranked).any { it.contains("No change needed") })
    }

    @Test fun tipsForOpenDnsUseStaticIpBecauseItHasNoPrivateDnsHost() {
        val ranked = rank(listOf(DnsServerResult("OpenDNS", "208.67.222.222", 9.0, 4, 4)))
        val tips = dnsTips(ranked)
        assertTrue(tips.any { it.contains("Static, DNS 208.67.222.222") })
    }

    @Test fun tipsWhenNothingAnswers() {
        val tips = dnsTips(listOf(DnsServerResult("Google", "8.8.8.8", null, 0, 4)))
        assertEquals(1, tips.size)
        assertTrue(tips[0].startsWith("No DNS server answered"))
    }

    @Test fun providerListMatchesSpec() {
        assertEquals(
            listOf("1.1.1.1", "8.8.8.8", "9.9.9.9", "208.67.222.222", "94.140.14.14"),
            PUBLIC_DNS_PROVIDERS.map { it.ip },
        )
        assertNotNull(PUBLIC_DNS_PROVIDERS.first { it.ip == "9.9.9.9" }.privateDnsHost)
    }

    private fun fakeReplyFor(query: ByteArray): ByteArray {
        val id = ((query[0].toInt() and 0xFF) shl 8) or (query[1].toInt() and 0xFF)
        return fakeReply(id, rcode = 0, answers = 1)
    }

    private fun fakeReply(id: Int, rcode: Int, answers: Int): ByteArray = byteArrayOf(
        (id shr 8).toByte(), id.toByte(),
        0x81.toByte(), (0x80 or rcode).toByte(),  // QR, RD, RA, rcode
        0, 1, (answers shr 8).toByte(), answers.toByte(), 0, 0, 0, 0,
    )
}
