package org.opensweep.tv.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.GraphicEq
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.SettingsEthernet
import androidx.compose.material.icons.outlined.SignalWifiOff
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.Icon
import androidx.tv.material3.Text
import org.opensweep.tv.data.ConnectionInfo
import org.opensweep.tv.net.describeDownload
import org.opensweep.tv.net.describeLatency
import org.opensweep.tv.net.signalPercent
import org.opensweep.tv.net.signalQuality
import org.opensweep.tv.net.wifiBand
import org.opensweep.tv.net.wifiTips
import org.opensweep.tv.ui.Body
import org.opensweep.tv.ui.Caption
import org.opensweep.tv.ui.Card
import org.opensweep.tv.ui.IconBadge
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.MeterBar
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.PageTitle
import org.opensweep.tv.ui.Pill
import org.opensweep.tv.ui.SectionLabel
import org.opensweep.tv.ui.StatTile
import org.opensweep.tv.ui.fmt0
import org.opensweep.tv.ui.fmt1

@Composable
private fun SignalBars(percent: Int, color: Color) {
    Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        (1..4).forEach { i ->
            val on = percent >= i * 25 - 12
            Box(
                Modifier.width(7.dp).height((8 + i * 7).dp)
                    .background(if (on) color else Color(0x26FFFFFF), RoundedCornerShape(2.dp)),
            )
        }
    }
}

@Composable
private fun ConnectionCard(c: ConnectionInfo?) {
    Card(Modifier.fillMaxWidth()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            val icon = when (c?.transport) {
                "Wi-Fi" -> Icons.Outlined.Wifi
                "Ethernet" -> Icons.Outlined.SettingsEthernet
                null, "Offline" -> Icons.Outlined.SignalWifiOff
                else -> Icons.Outlined.Wifi
            }
            IconBadge(icon, if (c?.transport == "Offline") OsColors.Danger else OsColors.AccentBright, 56.dp)
            Spacer(Modifier.width(20.dp))
            Column(Modifier.weight(1f)) {
                Body(
                    when {
                        c == null -> "Reading connection…"
                        c.transport == "Wi-Fi" -> "Wi-Fi" + (c.rssiDbm?.let { " · ${signalQuality(it)} signal" } ?: "")
                        c.transport == "Ethernet" -> "Ethernet · wired"
                        else -> c.transport
                    },
                    size = 20, weight = FontWeight.SemiBold,
                )
                Caption(
                    when {
                        c == null -> ""
                        c.transport == "Ethernet" -> "The most stable option for 4K streaming."
                        c.dnsServers.isNotEmpty() -> "DNS in use: ${c.dnsServers.joinToString(", ")}"
                        else -> ""
                    },
                )
            }
            if (c?.transport == "Wi-Fi") {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    c.frequencyMhz?.let { Pill(wifiBand(it), OsColors.Info, 15.sp) }
                    c.linkSpeedMbps?.let { Pill("Link $it Mbps", OsColors.Muted, 15.sp) }
                    c.rssiDbm?.let {
                        Spacer(Modifier.width(6.dp))
                        SignalBars(signalPercent(it), if (it < -67) OsColors.Warn else OsColors.AccentBright)
                    }
                }
            }
        }
        if (c?.transport == "Wi-Fi" && c.rssiDbm != null && c.frequencyMhz != null) {
            wifiTips(c.frequencyMhz, c.rssiDbm).forEach { Caption("•  $it") }
        }
        if (c?.transport == "Ethernet" && c.dnsServers.isNotEmpty()) {
            Caption("DNS in use: ${c.dnsServers.joinToString(", ")}", OsColors.Faint)
        }
    }
}

@Composable
fun NetworkScreen(vm: MainViewModel) {
    val phase = vm.speedPhase
    val speedRunning = phase != null
    val dnsRunning = vm.dnsProgress != null
    ScreenList {
        item { PageTitle("Network", "Speed, latency, Wi-Fi signal and DNS") }
        item { ConnectionCard(vm.connection) }

        item { SectionLabel("Speed test", "speed.cloudflare.com") }
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                OsButton(if (speedRunning) "Testing…" else "Run speed test", vm::runSpeedTest, icon = Icons.Outlined.PlayArrow)
                Column(Modifier.weight(1f)) {
                    when {
                        speedRunning -> Caption(phase!!, OsColors.AccentBright)
                        vm.speedError != null -> Caption(vm.speedError!!, OsColors.Danger)
                        vm.downloadMbps != null -> {
                            Body(describeDownload(vm.downloadMbps!!), weight = FontWeight.Medium)
                            vm.latency?.let {
                                Caption(describeLatency(it) + if (it.lossPercent > 0) "  ${fmt0(it.lossPercent)}% of probes failed." else "")
                            }
                        }
                        else -> Caption("About 20 seconds. Can use a few hundred MB on fast connections.", OsColors.Faint)
                    }
                }
            }
        }

        item {
            Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    StatTile(Icons.Outlined.ArrowDownward, vm.downloadMbps?.let(::fmt1) ?: "–", "Mbps", "Download",
                        Modifier.weight(1f), active = phase?.contains("download") == true)
                    StatTile(Icons.Outlined.ArrowUpward, vm.uploadMbps?.let(::fmt1) ?: "–", "Mbps", "Upload",
                        Modifier.weight(1f), tint = OsColors.Info, active = phase?.contains("upload") == true)
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    StatTile(Icons.Outlined.Timer, vm.latency?.medianMs?.let(::fmt0) ?: "–", "ms", "Latency",
                        Modifier.weight(1f), tint = OsColors.Warn, active = phase?.contains("latency") == true)
                    StatTile(Icons.Outlined.GraphicEq, vm.latency?.jitterMs?.let(::fmt1) ?: "–", "ms", "Jitter",
                        Modifier.weight(1f), tint = OsColors.Warn)
                }
            }
        }
        item { SectionLabel("DNS benchmark", "Lookup time, fastest first") }
        item {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                OsButton(if (dnsRunning) "Benchmarking…" else "Run DNS benchmark", vm::runDnsBenchmark, icon = Icons.Outlined.Dns, primary = false)
                Column(Modifier.weight(1f)) {
                    val p = vm.dnsProgress
                    if (p != null) {
                        Caption("Timing lookups… ${(p * 100).toInt()}%", OsColors.AccentBright)
                        Spacer(Modifier.height(6.dp))
                        MeterBar(p, height = 6.dp)
                    } else if (vm.dnsResults.isEmpty()) {
                        Caption("Compares Cloudflare, Google, Quad9, OpenDNS, AdGuard and your current DNS.", OsColors.Faint)
                    }
                }
            }
        }
        if (vm.dnsResults.isNotEmpty()) {
            val maxMs = vm.dnsResults.mapNotNull { it.medianMs }.maxOrNull() ?: 1.0
            itemsIndexed(vm.dnsResults, key = { _, r -> r.ip }) { i, r ->
                val fastest = i == 0 && r.usable
                ListRow(
                    title = r.name + if (r.isCurrent && !r.name.startsWith("Your current")) "  (current)" else "",
                    subtitle = "${r.ip}  ·  ${r.successes}/${r.attempts} answered",
                    leading = {
                        Box(
                            Modifier.size(44.dp).background(
                                if (fastest) OsColors.Accent else OsColors.SurfaceHi, CircleShape,
                            ),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("${i + 1}", fontSize = 18.sp, fontWeight = FontWeight.Bold, color = if (fastest) Color.White else OsColors.Muted)
                        }
                    },
                    trailing = {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            if (fastest) Pill("Fastest", OsColors.AccentBright, 14.sp)
                            Text(
                                r.medianMs?.let { "${fmt0(it)} ms" } ?: "No answer",
                                fontSize = 18.sp, fontWeight = FontWeight.SemiBold,
                                color = if (r.usable) OsColors.Text else OsColors.Danger,
                            )
                        }
                    },
                    bar = r.medianMs?.let { (it / maxMs).toFloat() } ?: 0f,
                    barColor = if (fastest) OsColors.AccentBright else OsColors.AccentBright.copy(alpha = 0.45f),
                    onClick = {},
                )
            }
            item {
                Card(Modifier.fillMaxWidth(), brush = OsColors.HeroBrush) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.Lightbulb, null, tint = OsColors.Warn, modifier = Modifier.size(24.dp))
                        Spacer(Modifier.width(12.dp))
                        Body("Tips", size = 18, weight = FontWeight.SemiBold)
                    }
                    vm.dnsTipsList.forEach { Body("•  $it", OsColors.Text, 16) }
                }
            }
        }
    }
}
