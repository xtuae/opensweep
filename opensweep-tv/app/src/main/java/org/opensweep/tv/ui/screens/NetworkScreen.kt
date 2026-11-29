package org.opensweep.tv.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.opensweep.tv.net.describeDownload
import org.opensweep.tv.net.describeLatency
import org.opensweep.tv.net.signalPercent
import org.opensweep.tv.net.signalQuality
import org.opensweep.tv.net.wifiBand
import org.opensweep.tv.net.wifiTips
import org.opensweep.tv.ui.BigStat
import org.opensweep.tv.ui.Body
import org.opensweep.tv.ui.Label
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.MeterBar
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.Panel
import org.opensweep.tv.ui.ScreenHeader
import org.opensweep.tv.ui.fmt0
import org.opensweep.tv.ui.fmt1

@Composable
fun NetworkScreen(vm: MainViewModel) {
    val c = vm.connection
    val speedRunning = vm.speedPhase != null
    val dnsRunning = vm.dnsProgress != null
    ScreenList {
        item { ScreenHeader("Network", "Speed, latency, Wi-Fi signal and DNS") }

        // Connection (local information only, no network requests).
        item {
            Panel {
                Label("Connection")
                if (c == null) {
                    Body("Reading…")
                } else if (c.transport == "Wi-Fi") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Body("Wi-Fi · ${c.frequencyMhz?.let(::wifiBand) ?: "band unknown"}", size = 20)
                        Spacer(Modifier.width(20.dp))
                        c.rssiDbm?.let { Body("${signalQuality(it)} signal (${it} dBm)", OsColors.Muted) }
                        c.linkSpeedMbps?.let { Body(" · link $it Mbps", OsColors.Muted) }
                    }
                    c.rssiDbm?.let {
                        MeterBar(signalPercent(it) / 100f, if (it < -67) OsColors.Warn else OsColors.Accent)
                    }
                    if (c.rssiDbm != null && c.frequencyMhz != null) {
                        wifiTips(c.frequencyMhz, c.rssiDbm).forEach { Body("• $it", OsColors.Muted, 15) }
                    }
                } else {
                    Body(c.transport, size = 20)
                    if (c.transport == "Ethernet") Body("Wired: the most stable option for 4K streaming.", OsColors.Muted)
                }
                if (c != null && c.dnsServers.isNotEmpty()) {
                    Body("DNS in use: ${c.dnsServers.joinToString(", ")}", OsColors.Muted, 14)
                }
            }
        }

        item {
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                OsButton(if (speedRunning) "Testing…" else "Run speed test", vm::runSpeedTest)
                OsButton(if (dnsRunning) "Benchmarking…" else "Run DNS benchmark", vm::runDnsBenchmark, primary = false)
            }
        }
        item {
            Body(
                "Tests contact speed.cloudflare.com and the DNS servers listed below, only when you press a button. " +
                    "A speed test can use a few hundred MB on fast connections.",
                OsColors.Muted, 14,
            )
        }

        // Speed results
        if (speedRunning || vm.downloadMbps != null || vm.latency != null || vm.speedError != null) {
            item {
                Panel {
                    Label(vm.speedPhase ?: "Speed test")
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        BigStat(vm.downloadMbps?.let(::fmt1) ?: "–", "Mbps", "Download")
                        BigStat(vm.uploadMbps?.let(::fmt1) ?: "–", "Mbps", "Upload")
                        BigStat(vm.latency?.medianMs?.let(::fmt0) ?: "–", "ms", "Latency")
                        BigStat(vm.latency?.jitterMs?.let(::fmt1) ?: "–", "ms", "Jitter")
                    }
                    if (!speedRunning) {
                        vm.downloadMbps?.let { Body(describeDownload(it)) }
                        vm.latency?.let {
                            Body(describeLatency(it), OsColors.Muted)
                            if (it.lossPercent > 0) Body("${fmt0(it.lossPercent)}% of latency probes failed.", OsColors.Warn)
                        }
                    }
                    vm.speedError?.let { Body(it, OsColors.Danger) }
                }
            }
        }

        // DNS results
        vm.dnsProgress?.let { p ->
            item {
                Panel {
                    Label("DNS benchmark")
                    Body("Timing lookups… ${(p * 100).toInt()}%")
                    MeterBar(p)
                }
            }
        }
        if (vm.dnsResults.isNotEmpty()) {
            val maxMs = vm.dnsResults.mapNotNull { it.medianMs }.maxOrNull() ?: 1.0
            item { Label("DNS results · median lookup time, fastest first") }
            items(vm.dnsResults, key = { it.ip }) { r ->
                ListRow(
                    title = r.name + if (r.isCurrent) " (current)" else "",
                    subtitle = "${r.ip} · ${r.successes}/${r.attempts} answered",
                    trailing = r.medianMs?.let { "${fmt0(it)} ms" } ?: "no answer",
                    trailingColor = if (r.usable) OsColors.Text else OsColors.Danger,
                    bar = r.medianMs?.let { (it / maxMs).toFloat() } ?: 0f,
                    onClick = {},
                )
            }
            item {
                Panel(accent = OsColors.Accent) {
                    Label("Tips")
                    vm.dnsTipsList.forEach { Body("• $it") }
                }
            }
        }
    }
}
