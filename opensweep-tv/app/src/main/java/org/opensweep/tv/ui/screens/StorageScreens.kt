package org.opensweep.tv.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Apps
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.DeleteSweep
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.Icon
import androidx.tv.material3.Text
import org.opensweep.tv.BuildConfig
import org.opensweep.tv.data.AppInfo
import org.opensweep.tv.data.SystemAccess
import org.opensweep.tv.ui.AppIcon
import org.opensweep.tv.ui.Body
import org.opensweep.tv.ui.Caption
import org.opensweep.tv.ui.Card
import org.opensweep.tv.ui.IconBadge
import org.opensweep.tv.ui.LegendDot
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.Notice
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.PageTitle
import org.opensweep.tv.ui.Pill
import org.opensweep.tv.ui.RingGauge
import org.opensweep.tv.ui.SectionLabel
import org.opensweep.tv.ui.SegmentedBar
import org.opensweep.tv.ui.formatAgo
import org.opensweep.tv.ui.formatBytes
import org.opensweep.tv.ui.OsColors.HeroBrush

/** TV-safe margins (overscan) around every screen. */
val ScreenPadding = PaddingValues(start = 44.dp, end = 56.dp, top = 40.dp, bottom = 56.dp)

/** Shared scaffold: a lazy column so the D-pad can move from the buttons down into the list. */
@Composable
fun ScreenList(content: LazyListScope.() -> Unit) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = ScreenPadding,
        verticalArrangement = Arrangement.spacedBy(12.dp),
        content = content,
    )
}

@Composable
fun UsageAccessNotice(why: String) {
    val context = LocalContext.current
    var opened by remember { mutableStateOf<Boolean?>(null) }
    Notice(
        icon = Icons.Outlined.Lock,
        title = "Allow Usage Access (one time)",
        text = "$why In the list that opens, pick OpenSweep and switch it on, then press Back.",
        actions = {
            OsButton("Open settings", { opened = SystemAccess.openUsageAccessSettings(context) }, icon = Icons.Outlined.OpenInNew)
        },
        footer = {
            if (opened == false) {
                Spacer(Modifier.height(4.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.Terminal, null, tint = OsColors.Warn, modifier = Modifier.size(22.dp))
                    Spacer(Modifier.width(10.dp))
                    Caption("This TV hides that screen. Grant it once from a computer:  ", OsColors.Warn)
                    Text(SystemAccess.usageAccessAdbCommand(context), fontSize = 14.sp, color = OsColors.AccentBright)
                }
            }
        },
    )
}

@Composable
private fun AppRow(app: AppInfo, subtitle: String, trailing: String, trailingColor: androidx.compose.ui.graphics.Color = OsColors.Text, bar: Float? = null, onClick: () -> Unit) {
    ListRow(
        title = app.label,
        subtitle = subtitle,
        leading = { AppIcon(app.icon) },
        trailing = { Text(trailing, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = trailingColor) },
        bar = bar,
        onClick = onClick,
    )
}

@Composable
fun StorageOverviewScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val s = vm.storage
    val sized = vm.apps.filter { it.totalBytes != null }.sortedByDescending { it.totalBytes }
    val maxBytes = sized.firstOrNull()?.totalBytes?.toFloat() ?: 1f
    val appsBytes = sized.sumOf { it.totalBytes ?: 0 }
    ScreenList {
        item { PageTitle("Storage", "What's using space on this TV") }
        item {
            Card(Modifier.fillMaxWidth(), brush = HeroBrush, padding = 32.dp) {
                if (s == null) {
                    Body("Reading storage…", OsColors.Muted)
                } else {
                    val used = s.usedBytes.toFloat() / s.totalBytes.coerceAtLeast(1)
                    val low = s.freeBytes < s.totalBytes / 10
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        RingGauge(used, size = 168.dp, color = if (low) OsColors.Warn else OsColors.AccentBright) {
                            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                Text("${(used * 100).toInt()}%", fontSize = 40.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
                                Text("used", fontSize = 15.sp, color = OsColors.Muted)
                            }
                        }
                        Spacer(Modifier.width(44.dp))
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                            Column {
                                Text(formatBytes(s.freeBytes) + " free", fontSize = 34.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
                                Caption("of ${formatBytes(s.totalBytes)} · ${vm.apps.size} apps")
                            }
                            if (vm.hasUsageAccess && appsBytes > 0) {
                                val appsF = appsBytes.toFloat() / s.totalBytes
                                val otherF = (used - appsF).coerceAtLeast(0f)
                                SegmentedBar(listOf(appsF to OsColors.AccentBright, otherF to OsColors.Muted.copy(alpha = 0.55f)))
                                Row(Modifier.fillMaxWidth()) {
                                    Box(Modifier.weight(1f)) { LegendDot(OsColors.AccentBright, "Apps", formatBytes(appsBytes)) }
                                    Box(Modifier.weight(1f)) { LegendDot(OsColors.Muted.copy(alpha = 0.55f), "System", formatBytes((s.usedBytes - appsBytes).coerceAtLeast(0))) }
                                    Box(Modifier.weight(1f)) { LegendDot(androidx.compose.ui.graphics.Color(0x33FFFFFF), "Free", formatBytes(s.freeBytes)) }
                                }
                            } else {
                                SegmentedBar(listOf(used to if (low) OsColors.Warn else OsColors.AccentBright))
                            }
                        }
                    }
                }
            }
        }
        if (!vm.hasUsageAccess) item { UsageAccessNotice("Android shares per-app sizes only with apps you allow.") }
        if (vm.appsLoading) item { Caption("Loading apps…") }
        if (sized.isNotEmpty()) {
            item { SectionLabel("Biggest apps", "Select to open App info") }
            items(sized.take(60), key = { it.packageName }) { app ->
                AppRow(
                    app,
                    subtitle = "App ${formatBytes(app.appBytes)}  ·  Data ${formatBytes(app.dataBytes)}  ·  Cache ${formatBytes(app.cacheBytes)}",
                    trailing = formatBytes(app.totalBytes),
                    bar = (app.totalBytes ?: 0) / maxBytes,
                ) { SystemAccess.openAppInfo(context, app.packageName) }
            }
        }
    }
}

@Composable
fun CachesScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val withCache = vm.apps.filter { (it.cacheBytes ?: 0) > 0 }.sortedByDescending { it.cacheBytes }
    val totalCache = withCache.sumOf { it.cacheBytes ?: 0 }
    var noScreen by remember { mutableStateOf(false) }
    ScreenList {
        item { PageTitle("Clear caches", "Temporary files apps rebuild on their own. Safe to clear.") }
        item {
            Card(Modifier.fillMaxWidth(), brush = HeroBrush, padding = 32.dp) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconBadge(Icons.Outlined.CleaningServices, size = 72.dp)
                    Spacer(Modifier.width(28.dp))
                    Column(Modifier.weight(1f)) {
                        Text(
                            if (vm.hasUsageAccess) formatBytes(totalCache) else "—",
                            fontSize = 44.sp, fontWeight = FontWeight.Bold, color = OsColors.Text,
                        )
                        Caption(if (vm.hasUsageAccess) "cached by ${withCache.size} apps" else "Allow Usage Access to see cache sizes")
                    }
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    OsButton("Free up space", { noScreen = !SystemAccess.openFreeUpSpace(context) }, icon = Icons.Outlined.DeleteSweep)
                    OsButton("Clear OpenSweep cache · ${formatBytes(vm.ownCacheBytes)}", vm::clearOwnCache, primary = false)
                }
                if (noScreen) Caption("This TV has no storage settings screen OpenSweep can open.", OsColors.Warn)
                Caption(
                    "Android 11+ lets only the system clear other apps' caches, so OpenSweep opens those system screens " +
                        "instead of pretending. Or pick an app below and choose \"Clear cache\".",
                    OsColors.Faint,
                )
            }
        }
        if (!vm.hasUsageAccess) item { UsageAccessNotice("Needed to see how much cache each app holds.") }
        if (withCache.isNotEmpty()) item { SectionLabel("Apps by cache size", "Select to open App info") }
        items(withCache.take(80), key = { it.packageName }) { app ->
            AppRow(
                app,
                subtitle = app.packageName,
                trailing = formatBytes(app.cacheBytes),
                bar = (app.cacheBytes ?: 0).toFloat() / (withCache.first().cacheBytes ?: 1).coerceAtLeast(1),
            ) { SystemAccess.openAppInfo(context, app.packageName) }
        }
    }
}

@Composable
fun UnusedAppsScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val candidates = vm.uninstallCandidates()
    val now = System.currentTimeMillis()
    val stale = candidates.filter { (it.lastUsedMs ?: Long.MAX_VALUE) < now - 30L * 86_400_000 }
    ScreenList {
        item { PageTitle("Unused apps", "Apps you installed, least recently used first") }
        if (!vm.hasUsageAccess) {
            item { UsageAccessNotice("Needed to know when you last opened each app.") }
        } else if (candidates.isNotEmpty()) {
            item {
                Card(Modifier.fillMaxWidth(), brush = HeroBrush, padding = 32.dp) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        IconBadge(Icons.Outlined.Apps, size = 72.dp)
                        Spacer(Modifier.width(28.dp))
                        Column(Modifier.weight(1f)) {
                            Text("${stale.size}", fontSize = 44.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
                            Caption("not opened in the last 30 days · ${formatBytes(stale.sumOf { it.totalBytes ?: 0 })} could be freed")
                        }
                    }
                    Caption(
                        "Select an app to uninstall it. Android asks you to confirm, so nothing is removed by accident.",
                        OsColors.Faint,
                    )
                }
            }
        }
        if (candidates.isEmpty() && !vm.appsLoading) {
            item {
                Card(Modifier.fillMaxWidth()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        IconBadge(Icons.Outlined.CheckCircle)
                        Spacer(Modifier.width(16.dp))
                        Body("No apps you installed yourself. Nothing to tidy up here.", OsColors.Muted)
                    }
                }
            }
        } else if (candidates.isNotEmpty()) {
            item { SectionLabel("Your apps", "${candidates.size} apps") }
        }
        items(candidates, key = { it.packageName }) { app ->
            val last = app.lastUsedMs
            val (label, color) = when {
                last == null -> "—" to OsColors.Muted
                last == 0L -> "Never used" to OsColors.Warn
                last < now - 90L * 86_400_000 -> formatAgo(last) to OsColors.Warn
                else -> formatAgo(last) to OsColors.AccentBright
            }
            ListRow(
                title = app.label,
                subtitle = "${formatBytes(app.totalBytes)}  ·  installed ${if (app.installedMs > 0) formatAgo(app.installedMs) else "—"}",
                leading = { AppIcon(app.icon) },
                trailing = { Pill(label, color) },
                onClick = { SystemAccess.requestUninstall(context, app.packageName) },
            )
        }
    }
}

@Composable
fun AboutScreen() {
    val promises = listOf(
        "No ads, tracking, analytics or bundled software.",
        "Goes online only when you run the speed test or DNS benchmark.",
        "No fake boosters. Android manages memory itself, so there's no RAM cleaner.",
        "Nothing is deleted or uninstalled without your confirmation.",
    )
    ScreenList {
        item { PageTitle("About", "Free and open source · MIT license") }
        item {
            Card(Modifier.fillMaxWidth(), brush = HeroBrush, padding = 32.dp) {
                Body("Our promises", size = 20, weight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                promises.forEach {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Outlined.CheckCircle, null, tint = OsColors.AccentBright, modifier = Modifier.size(24.dp))
                        Spacer(Modifier.width(14.dp))
                        Body(it)
                    }
                }
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Body("Also on your computer", size = 18, weight = FontWeight.SemiBold)
                Caption("OpenSweep runs on macOS, Windows and Linux with the same look and the same rules.")
            }
        }
        item { Caption("Version ${BuildConfig.VERSION_NAME} (${BuildConfig.FLAVOR})", OsColors.Faint) }
    }
}
