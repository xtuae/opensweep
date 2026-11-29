package org.opensweep.tv.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import org.opensweep.tv.data.SystemAccess
import org.opensweep.tv.ui.Body
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.MeterBar
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.Panel
import org.opensweep.tv.ui.ScreenHeader
import org.opensweep.tv.ui.formatAgo
import org.opensweep.tv.ui.formatBytes

val ScreenPadding = PaddingValues(start = 40.dp, end = 48.dp, top = 36.dp, bottom = 48.dp)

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
fun UsageAccessGuide(vm: MainViewModel, why: String) {
    val context = LocalContext.current
    var opened by remember { mutableStateOf<Boolean?>(null) }
    Panel(accent = OsColors.Warn) {
        Body("One-time step: allow Usage Access", size = 20)
        Body(why, OsColors.Muted)
        Body(
            "1. Press the button below.  2. Pick OpenSweep.  3. Turn on \"Permit usage access\".  " +
                "4. Press Back to return here.",
        )
        Spacer(Modifier.height(4.dp))
        OsButton("Open Usage Access settings", {
            opened = SystemAccess.openUsageAccessSettings(context)
        })
        if (opened == false) {
            Body(
                "This TV's Settings app doesn't include the Usage Access screen (common on Android TV). " +
                    "You can grant it once from a computer with adb:",
                OsColors.Warn,
            )
            Body(SystemAccess.usageAccessAdbCommand(context), OsColors.AccentBright)
        }
        Body("OpenSweep only reads sizes and last-used dates. Nothing leaves your TV.", OsColors.Muted, 14)
    }
}

@Composable
fun StorageOverviewScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val s = vm.storage
    val sized = vm.apps.filter { it.totalBytes != null }.sortedByDescending { it.totalBytes }
    val maxBytes = sized.firstOrNull()?.totalBytes?.toFloat() ?: 1f
    ScreenList {
        item { ScreenHeader("Storage", "What's using space on this TV") }
        item {
            Panel {
                if (s == null) {
                    Body("Reading storage…")
                } else {
                    Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier) {
                        Body("${formatBytes(s.usedBytes)} used of ${formatBytes(s.totalBytes)}", size = 22)
                    }
                    MeterBar(
                        s.usedBytes.toFloat() / s.totalBytes.coerceAtLeast(1),
                        color = if (s.freeBytes < s.totalBytes / 10) OsColors.Warn else OsColors.Accent,
                    )
                    Body("${formatBytes(s.freeBytes)} free · ${vm.apps.size} apps", OsColors.Muted)
                }
            }
        }
        if (!vm.hasUsageAccess) {
            item { UsageAccessGuide(vm, "Android only shares per-app sizes with apps you allow.") }
        }
        if (vm.appsLoading) item { Body("Loading apps…", OsColors.Muted) }
        if (sized.isNotEmpty()) {
            item { Body("Biggest apps · select one to open its App info page", OsColors.Muted) }
            items(sized.take(60), key = { it.packageName }) { app ->
                ListRow(
                    title = app.label,
                    subtitle = "App ${formatBytes(app.appBytes)} · Data ${formatBytes(app.dataBytes)} · Cache ${formatBytes(app.cacheBytes)}",
                    trailing = formatBytes(app.totalBytes),
                    icon = app.icon,
                    bar = (app.totalBytes ?: 0) / maxBytes,
                    onClick = { SystemAccess.openAppInfo(context, app.packageName) },
                )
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
        item { ScreenHeader("Clear caches", "Temporary files apps can rebuild. Clearing them is safe.") }
        item {
            Panel {
                Body("OpenSweep's own cache: ${formatBytes(vm.ownCacheBytes)}", size = 20)
                OsButton("Clear OpenSweep cache", vm::clearOwnCache)
            }
        }
        item {
            Panel(accent = OsColors.Accent) {
                Body("Other apps' caches" + if (vm.hasUsageAccess) ": ${formatBytes(totalCache)} in total" else "", size = 20)
                Body(
                    "Since Android 11, no third-party app is allowed to clear other apps' caches; " +
                        "apps that claim to are only clearing their own. OpenSweep takes you straight to the " +
                        "system screens that can do it.",
                    OsColors.Muted,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    OsButton("Open \"Free up space\"", {
                        noScreen = !SystemAccess.openFreeUpSpace(context)
                    })
                }
                if (noScreen) Body("This TV has no storage settings screen OpenSweep can open.", OsColors.Warn)
                Body("Or select an app below → \"Clear cache\" on its App info page.", OsColors.Muted, 14)
            }
        }
        if (!vm.hasUsageAccess) {
            item { UsageAccessGuide(vm, "Needed to see how much cache each app holds.") }
        }
        items(withCache.take(80), key = { it.packageName }) { app ->
            ListRow(
                title = app.label,
                subtitle = app.packageName,
                trailing = formatBytes(app.cacheBytes),
                icon = app.icon,
                onClick = { SystemAccess.openAppInfo(context, app.packageName) },
            )
        }
    }
}

@Composable
fun UnusedAppsScreen(vm: MainViewModel) {
    val context = LocalContext.current
    val candidates = vm.uninstallCandidates()
    ScreenList {
        item { ScreenHeader("Unused apps", "Apps you installed, least recently used first") }
        if (!vm.hasUsageAccess) {
            item { UsageAccessGuide(vm, "Needed to know when you last opened each app.") }
        } else {
            item {
                Body(
                    "Select an app to uninstall it. Android shows its own confirmation, so nothing is removed " +
                        "unless you confirm there. Android keeps about 2 years of usage history.",
                    OsColors.Muted,
                )
            }
        }
        if (candidates.isEmpty() && !vm.appsLoading) {
            item { Body("No user-installed apps found.", OsColors.Muted) }
        }
        items(candidates, key = { it.packageName }) { app ->
            val last = app.lastUsedMs
            val usedText = when {
                last == null -> "Last used: needs Usage Access"
                last == 0L -> "No recorded use"
                else -> "Last used ${formatAgo(last)}"
            }
            ListRow(
                title = app.label,
                subtitle = "$usedText · installed ${if (app.installedMs > 0) formatAgo(app.installedMs) else "—"}",
                trailing = formatBytes(app.totalBytes),
                trailingColor = if (last == 0L) OsColors.Warn else OsColors.Text,
                icon = app.icon,
                onClick = { SystemAccess.requestUninstall(context, app.packageName) },
            )
        }
    }
}

@Composable
fun AboutScreen() {
    ScreenList {
        item { ScreenHeader("About OpenSweep", "Free and open source · MIT license") }
        item {
            Panel {
                Body("What OpenSweep promises", size = 20)
                Body("• No ads, no tracking, no analytics, no bundled software.")
                Body("• No network access except the speed test (speed.cloudflare.com) and the DNS benchmark, and only when you press their buttons.")
                Body("• No fake \"boosters\". Android manages memory itself; killing apps makes them restart and use more power, so OpenSweep has no RAM booster.")
                Body("• Nothing is deleted or uninstalled without a confirmation step.")
            }
        }
        item {
            Panel {
                Body("Desktop version", size = 20)
                Body("OpenSweep also runs on macOS, Windows and Linux with the same look and the same rules.", OsColors.Muted)
            }
        }
        item {
            Column { Body("Version ${org.opensweep.tv.BuildConfig.VERSION_NAME} (${org.opensweep.tv.BuildConfig.FLAVOR})", OsColors.Muted, 14) }
        }
    }
}
