package org.opensweep.tv.net

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SpeedMathTest {

    @Test fun downloadUrlUsesCloudflareEndpoint() {
        assertEquals(
            "https://speed.cloudflare.com/__down?bytes=25000000",
            SpeedTestEndpoints.downloadUrl(25_000_000),
        )
        assertEquals("https://speed.cloudflare.com/__down?bytes=0", SpeedTestEndpoints.latencyUrl)
        assertEquals("https://speed.cloudflare.com/__up", SpeedTestEndpoints.UPLOAD_URL)
    }

    @Test fun downloadUrlRefusesRequestsCloudflareWouldReject() {
        assertThrows(IllegalArgumentException::class.java) { SpeedTestEndpoints.downloadUrl(25_000_001) }
        assertThrows(IllegalArgumentException::class.java) { SpeedTestEndpoints.downloadUrl(100_000_000) }
        assertThrows(IllegalArgumentException::class.java) { SpeedTestEndpoints.downloadUrl(-1) }
    }

    @Test fun mbpsConversion() {
        // 12.5 MB in 1 s = 100 Mbps
        assertEquals(100.0, mbps(12_500_000, 1_000_000_000), 1e-9)
        // 25 MB in 2 s = 100 Mbps
        assertEquals(100.0, mbps(25_000_000, 2_000_000_000), 1e-9)
        assertEquals(0.0, mbps(1000, 0), 0.0)
        assertEquals(0.0, mbps(0, 1_000_000_000), 0.0)
    }

    @Test fun meterIgnoresSlowStartWarmup() {
        val m = ThroughputMeter(warmupFraction = 0.25)
        m.record(0, 0)
        // First second: slow start, only 1 MB.
        m.record(1_000_000_000, 1_000_000)
        // Then a steady 100 Mbps (12.5 MB/s) for 3 more seconds.
        m.record(2_000_000_000, 13_500_000)
        m.record(3_000_000_000, 26_000_000)
        m.record(4_000_000_000, 38_500_000)
        // Warm-up cutoff = 1 s, so the result is the steady rate, not the 77 Mbps overall average.
        assertEquals(100.0, m.mbps(), 1e-6)
        assertEquals(38_500_000, m.totalBytes())
    }

    @Test fun meterWithoutWarmupIsOverallAverage() {
        val m = ThroughputMeter(warmupFraction = 0.0)
        m.record(0, 0)
        m.record(2_000_000_000, 25_000_000)
        assertEquals(100.0, m.mbps(), 1e-6)
    }

    @Test fun meterNeedsTwoSamples() {
        val m = ThroughputMeter()
        assertEquals(0.0, m.mbps(), 0.0)
        m.record(0, 0)
        assertEquals(0.0, m.mbps(), 0.0)
    }

    @Test fun meterRejectsNonMonotonicSamples() {
        val m = ThroughputMeter()
        m.record(1_000, 500)
        assertThrows(IllegalArgumentException::class.java) { m.record(500, 600) }
        assertThrows(IllegalArgumentException::class.java) { m.record(2_000, 100) }
    }

    @Test fun latencyStatsMedianJitterAndLoss() {
        val s = LatencyStats.from(listOf(10.0, 20.0, null, 14.0, 12.0))!!
        assertEquals(13.0, s.medianMs, 1e-9)          // median of 10, 12, 14, 20
        assertEquals(10.0, s.minMs, 0.0)
        assertEquals(20.0, s.maxMs, 0.0)
        // consecutive diffs of successful samples: |20-10|, |14-20|, |12-14| = 10, 6, 2 -> 6
        assertEquals(6.0, s.jitterMs, 1e-9)
        assertEquals(20.0, s.lossPercent, 1e-9)
        assertEquals(5, s.samples)
    }

    @Test fun latencyStatsEdgeCases() {
        assertNull(LatencyStats.from(emptyList()))
        assertNull(LatencyStats.from(listOf(null, null)))
        val one = LatencyStats.from(listOf(42.0))!!
        assertEquals(0.0, one.jitterMs, 0.0)
        assertEquals(42.0, one.medianMs, 0.0)
    }

    @Test fun medianOddAndEven() {
        assertEquals(3.0, median(listOf(5.0, 1.0, 3.0)), 0.0)
        assertEquals(2.5, median(listOf(4.0, 1.0, 3.0, 2.0)), 0.0)
    }

    @Test fun plainLanguageDescriptions() {
        assertTrue(describeDownload(3.0).contains("buffering"))
        assertTrue(describeDownload(50.0).contains("4K"))
        val good = LatencyStats.from(listOf(10.0, 11.0, 12.0))!!
        assertTrue(describeLatency(good).startsWith("Excellent"))
        val bad = LatencyStats.from(listOf(100.0, 200.0, 150.0))!!
        assertTrue(describeLatency(bad).startsWith("High"))
    }

    @Test fun wifiBandAndSignal() {
        assertEquals("2.4 GHz", wifiBand(2437))
        assertEquals("5 GHz", wifiBand(5180))
        assertEquals("6 GHz", wifiBand(5955))
        assertEquals("Unknown band", wifiBand(-1))
        assertEquals("Excellent", signalQuality(-50))
        assertEquals("Good", signalQuality(-60))
        assertEquals("Fair", signalQuality(-70))
        assertEquals("Weak", signalQuality(-80))
        assertEquals("Very weak", signalQuality(-90))
        assertEquals(100, signalPercent(-40))
        assertEquals(0, signalPercent(-110))
        assertEquals(60, signalPercent(-70))
        assertTrue(wifiTips(2437, -50).any { it.contains("5 GHz") })
        assertTrue(wifiTips(5180, -50).single().contains("healthy"))
    }
}
