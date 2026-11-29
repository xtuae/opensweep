package org.opensweep.tv.net

import kotlin.math.abs

/** Pure, Android-free helpers for the speed test. Everything here is unit-tested. */
object SpeedTestEndpoints {
    const val BASE = "https://speed.cloudflare.com"

    /** Cloudflare answers 403 for larger single requests, so never ask for more than this. */
    const val MAX_DOWNLOAD_BYTES = 25_000_000L

    fun downloadUrl(bytes: Long): String {
        require(bytes in 0..MAX_DOWNLOAD_BYTES) {
            "Cloudflare rejects requests above $MAX_DOWNLOAD_BYTES bytes (got $bytes)"
        }
        return "$BASE/__down?bytes=$bytes"
    }

    const val UPLOAD_URL = "$BASE/__up"

    /** A zero-byte download is the cheapest round trip for measuring latency. */
    val latencyUrl: String get() = downloadUrl(0)
}

/** Converts a byte count over a time span into megabits per second (1 Mbps = 1,000,000 bit/s). */
fun mbps(bytes: Long, nanos: Long): Double {
    if (nanos <= 0 || bytes <= 0) return 0.0
    return bytes * 8.0 / (nanos / 1e9) / 1e6
}

/**
 * Collects (time, cumulative bytes) samples while transfers run and turns them into a speed.
 *
 * TCP starts slowly, so the first [warmupFraction] of the run is ignored: the result is the
 * average rate between the end of the warm-up and the last sample. That matches what you get
 * when streaming a film, rather than a number inflated or deflated by connection setup.
 */
class ThroughputMeter(private val warmupFraction: Double = 0.25) {
    init {
        require(warmupFraction in 0.0..0.9)
    }

    private data class Sample(val nanos: Long, val bytes: Long)

    private val samples = ArrayList<Sample>()

    @Synchronized
    fun record(elapsedNanos: Long, cumulativeBytes: Long) {
        val last = samples.lastOrNull()
        require(last == null || (elapsedNanos >= last.nanos && cumulativeBytes >= last.bytes)) {
            "samples must be monotonic"
        }
        samples += Sample(elapsedNanos, cumulativeBytes)
    }

    @Synchronized
    fun totalBytes(): Long = samples.lastOrNull()?.bytes ?: 0L

    /** Speed in Mbps after warm-up, or 0 if there is not enough data yet. */
    @Synchronized
    fun mbps(): Double {
        if (samples.size < 2) return 0.0
        val end = samples.last()
        val cutoff = (end.nanos * warmupFraction).toLong()
        val start = samples.lastOrNull { it.nanos <= cutoff } ?: samples.first()
        if (start === end) return mbps(end.bytes, end.nanos)
        return mbps(end.bytes - start.bytes, end.nanos - start.nanos)
    }
}

/** Latency summary from a list of round-trip samples in milliseconds (null = request failed). */
data class LatencyStats(
    val medianMs: Double,
    val minMs: Double,
    val maxMs: Double,
    /** Mean absolute difference between consecutive successful samples (RFC 3550 style). */
    val jitterMs: Double,
    val lossPercent: Double,
    val samples: Int,
) {
    companion object {
        fun from(samplesMs: List<Double?>): LatencyStats? {
            val ok = samplesMs.filterNotNull()
            if (ok.isEmpty()) return null
            val jitter = if (ok.size < 2) 0.0 else ok.zipWithNext { a, b -> abs(b - a) }.average()
            val loss = (samplesMs.size - ok.size) * 100.0 / samplesMs.size
            return LatencyStats(
                medianMs = median(ok),
                minMs = ok.min(),
                maxMs = ok.max(),
                jitterMs = jitter,
                lossPercent = loss,
                samples = samplesMs.size,
            )
        }
    }
}

fun median(values: List<Double>): Double {
    require(values.isNotEmpty())
    val s = values.sorted()
    val mid = s.size / 2
    return if (s.size % 2 == 1) s[mid] else (s[mid - 1] + s[mid]) / 2.0
}

/** Plain-language reading of a result, so the numbers mean something to a non-expert. */
fun describeDownload(mbps: Double): String = when {
    mbps <= 0.0 -> "No result"
    mbps < 5 -> "Too slow for HD streaming; expect buffering."
    mbps < 15 -> "Fine for HD (1080p) on one TV."
    mbps < 25 -> "Good for HD; 4K may buffer at times."
    else -> "Great: enough for 4K HDR streaming."
}

fun describeLatency(stats: LatencyStats): String = when {
    stats.medianMs < 30 && stats.jitterMs < 10 -> "Excellent for gaming and video calls."
    stats.medianMs < 80 && stats.jitterMs < 30 -> "Good for streaming and casual gaming."
    else -> "High or unstable latency: cloud gaming and calls may stutter."
}
