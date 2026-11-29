package org.opensweep.tv.net

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.net.URL
import java.util.concurrent.atomic.AtomicLong
import kotlin.random.Random

/**
 * Talks to Cloudflare's public speed-test endpoints. Only ever runs when the user presses a
 * button; nothing here is scheduled or runs in the background.
 */
class SpeedTester(
    private val durationMs: Long = 8_000,
    /** Safety cap so a very fast link doesn't burn through a data allowance. */
    private val maxBytesPerTest: Long = 500_000_000,
) {
    data class Transfer(val mbps: Double, val bytes: Long)

    private fun open(url: String): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 5_000
            readTimeout = 10_000
            useCaches = false
            setRequestProperty("User-Agent", "OpenSweepTV")
        }

    /** One warm-up request (TLS handshake), then [count] timed zero-byte requests. */
    suspend fun latency(count: Int = 12): List<Double?> = withContext(Dispatchers.IO) {
        val samples: List<Double?> = (0..count).map {
            ensureActive()
            val t0 = System.nanoTime()
            try {
                val c = open(SpeedTestEndpoints.latencyUrl)
                c.inputStream.use { it.readBytes() }
                (System.nanoTime() - t0) / 1e6
            } catch (_: Exception) {
                null
            }
        }
        samples.drop(1)
    }

    suspend fun download(streams: Int = 4, onUpdate: (Double) -> Unit): Transfer =
        transfer(streams, onUpdate) { counter, deadline ->
            val c = open(SpeedTestEndpoints.downloadUrl(SpeedTestEndpoints.MAX_DOWNLOAD_BYTES))
            try {
                c.inputStream.use { input ->
                    val buf = ByteArray(64 * 1024)
                    while (System.nanoTime() < deadline && counter.get() < maxBytesPerTest) {
                        val n = input.read(buf)
                        if (n < 0) break
                        counter.addAndGet(n.toLong())
                    }
                }
            } finally {
                c.disconnect()
            }
        }

    suspend fun upload(streams: Int = 2, onUpdate: (Double) -> Unit): Transfer {
        val chunk = Random.nextBytes(64 * 1024)  // random so compression can't fake the result
        val requestBytes = 8L * 1024 * 1024
        return transfer(streams, onUpdate) { counter, deadline ->
            val c = open(SpeedTestEndpoints.UPLOAD_URL).apply {
                requestMethod = "POST"
                doOutput = true
                setFixedLengthStreamingMode(requestBytes)
                setRequestProperty("Content-Type", "application/octet-stream")
            }
            try {
                c.outputStream.use { out ->
                    var sent = 0L
                    while (sent < requestBytes) {
                        val n = minOf(chunk.size.toLong(), requestBytes - sent).toInt()
                        out.write(chunk, 0, n)
                        sent += n
                        counter.addAndGet(n.toLong())
                        if (System.nanoTime() >= deadline || counter.get() >= maxBytesPerTest) {
                            throw StopTransfer()
                        }
                    }
                }
                c.inputStream.use { it.readBytes() }
            } finally {
                c.disconnect()
            }
        }
    }

    private class StopTransfer : Exception()

    private suspend fun transfer(
        streams: Int,
        onUpdate: (Double) -> Unit,
        oneRequest: (AtomicLong, Long) -> Unit,
    ): Transfer = withContext(Dispatchers.IO) {
        val counter = AtomicLong()
        val meter = ThroughputMeter()
        val start = System.nanoTime()
        val deadline = start + durationMs * 1_000_000
        coroutineScope {
            repeat(streams) {
                launch {
                    while (isActive && System.nanoTime() < deadline && counter.get() < maxBytesPerTest) {
                        try {
                            oneRequest(counter, deadline)
                        } catch (_: StopTransfer) {
                            break
                        } catch (e: Exception) {
                            if (counter.get() == 0L && System.nanoTime() - start > 5_000_000_000) throw e
                            delay(200)
                        }
                    }
                }
            }
            launch {
                meter.record(0, 0)
                while (isActive && System.nanoTime() < deadline && counter.get() < maxBytesPerTest) {
                    delay(250)
                    meter.record(System.nanoTime() - start, counter.get())
                    onUpdate(meter.mbps())
                }
            }
        }
        meter.record(System.nanoTime() - start, counter.get())
        Transfer(meter.mbps(), counter.get())
    }
}

/** Plain UDP/53 DNS exchange, the same path the TV's own resolver uses. */
class UdpDnsTransport : DnsTransport {
    override suspend fun exchange(serverIp: String, query: ByteArray, timeoutMs: Int): ByteArray? =
        withContext(Dispatchers.IO) {
            try {
                DatagramSocket().use { socket ->
                    socket.soTimeout = timeoutMs
                    val addr = InetAddress.getByName(serverIp)  // literal IP: no lookup happens
                    socket.send(DatagramPacket(query, query.size, addr, 53))
                    val buf = ByteArray(1500)
                    val packet = DatagramPacket(buf, buf.size)
                    socket.receive(packet)
                    buf.copyOf(packet.length)
                }
            } catch (_: SocketTimeoutException) {
                null
            } catch (_: Exception) {
                null
            }
        }
}
