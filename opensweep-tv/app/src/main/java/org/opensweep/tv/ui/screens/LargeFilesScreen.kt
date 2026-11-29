package org.opensweep.tv.ui.screens

import android.app.Activity
import android.os.Build
import android.provider.MediaStore
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import org.opensweep.tv.BuildConfig
import org.opensweep.tv.data.LargeFile
import org.opensweep.tv.data.SystemAccess
import org.opensweep.tv.ui.Body
import org.opensweep.tv.ui.ConfirmDialog
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.Panel
import org.opensweep.tv.ui.ScreenHeader
import org.opensweep.tv.ui.formatAgo
import org.opensweep.tv.ui.formatBytes

@Composable
fun LargeFilesScreen(vm: MainViewModel) {
    val context = LocalContext.current
    var pendingDelete by remember { mutableStateOf<LargeFile?>(null) }
    var awaitingSystemDelete by remember { mutableStateOf<LargeFile?>(null) }
    var noAllFilesScreen by remember { mutableStateOf(false) }

    val permLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        vm.onResume()
        if (SystemAccess.hasMediaAccess(context)) vm.scanLargeFiles()
    }
    val systemDelete = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { r ->
        val f = awaitingSystemDelete
        if (r.resultCode == Activity.RESULT_OK && f != null) vm.onMediaDeleted(f)
        awaitingSystemDelete = null
    }

    val canScan = vm.hasAllFilesAccess || vm.hasMediaAccess
    // The "Allow" button disappears once access is granted; move focus to "Scan" instead of
    // letting it fall back to the sidebar.
    val scanFocus = remember { FocusRequester() }
    LaunchedEffect(canScan) { if (canScan) runCatching { scanFocus.requestFocus() } }

    ScreenList {
        item { ScreenHeader("Large files", "Files over 50 MB on internal storage and USB drives") }
        item {
            Panel {
                Body(
                    when {
                        vm.hasAllFilesAccess -> "Scanning every folder (All files access is on)."
                        vm.hasMediaAccess -> "Scanning photos, videos and music. " +
                            if (BuildConfig.ALL_FILES_ACCESS) "Allow All files access to include APKs, archives and downloads." else ""
                        else -> "OpenSweep needs permission to see your files."
                    },
                    OsColors.Muted,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    if (canScan) {
                        OsButton(if (vm.largeScanning) "Scanning…" else if (vm.largeScanned) "Scan again" else "Scan now", vm::scanLargeFiles, Modifier.focusRequester(scanFocus))
                    }
                    if (!vm.hasMediaAccess && !vm.hasAllFilesAccess) {
                        OsButton("Allow media access", { permLauncher.launch(SystemAccess.mediaPermissions()) })
                    }
                    if (BuildConfig.ALL_FILES_ACCESS && !vm.hasAllFilesAccess && Build.VERSION.SDK_INT >= 30) {
                        OsButton("Allow all files access", {
                            noAllFilesScreen = !SystemAccess.openAllFilesAccessSettings(context)
                        }, primary = canScan.not())
                    }
                }
                if (noAllFilesScreen) {
                    Body("This TV hides that setting. Grant it once from a computer:", OsColors.Warn)
                    Body(SystemAccess.allFilesAdbCommand(context), OsColors.AccentBright)
                }
                Body("App-private folders (Android/data) are off-limits to every app since Android 11.", OsColors.Muted, 14)
            }
        }
        if (vm.largeScanned && vm.largeFiles.isEmpty() && !vm.largeScanning) {
            item { Body("No files over 50 MB found.", OsColors.Muted) }
        }
        if (vm.largeFiles.isNotEmpty()) {
            item {
                Body(
                    "${vm.largeFiles.size} ${if (vm.largeFiles.size == 1) "file" else "files"} · ${formatBytes(vm.largeFiles.sumOf { it.sizeBytes })} · select one to delete it",
                    OsColors.Muted,
                )
            }
        }
        items(vm.largeFiles, key = { it.path + it.mediaUri }) { f ->
            ListRow(
                title = f.name,
                subtitle = "${f.volume} · ${f.path.substringBeforeLast('/')} · modified ${formatAgo(f.modifiedMs)}",
                trailing = formatBytes(f.sizeBytes),
                onClick = { pendingDelete = f },
            )
        }
    }

    pendingDelete?.let { f ->
        ConfirmDialog(
            title = "Delete ${f.name}?",
            message = "${formatBytes(f.sizeBytes)} on ${f.volume}.\n${f.path}\n\nThis can't be undone.",
            confirmText = "Delete",
            onDismiss = { pendingDelete = null },
            onConfirm = {
                pendingDelete = null
                if (f.mediaUri != null && Build.VERSION.SDK_INT >= 30) {
                    // Android 11+: the system shows its own "Allow OpenSweep to delete this?" prompt.
                    try {
                        val sender = MediaStore.createDeleteRequest(context.contentResolver, listOf(f.mediaUri)).intentSender
                        awaitingSystemDelete = f
                        systemDelete.launch(IntentSenderRequest.Builder(sender).build())
                    } catch (e: Exception) {
                        awaitingSystemDelete = null
                        vm.status = "Android didn't allow deleting ${f.name}: ${e.message}"
                    }
                } else {
                    vm.deleteDirect(f)
                }
            },
        )
    }
}
