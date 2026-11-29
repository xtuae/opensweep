package org.opensweep.tv.ui.screens

import android.app.Activity
import android.os.Build
import android.provider.MediaStore
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Android
import androidx.compose.material.icons.outlined.AudioFile
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.FolderZip
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.InsertDriveFile
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.PermMedia
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Usb
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.Text
import org.opensweep.tv.BuildConfig
import org.opensweep.tv.data.LargeFile
import org.opensweep.tv.data.SystemAccess
import org.opensweep.tv.ui.Caption
import org.opensweep.tv.ui.Card
import org.opensweep.tv.ui.ConfirmDialog
import org.opensweep.tv.ui.IconBadge
import org.opensweep.tv.ui.ListRow
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.Notice
import org.opensweep.tv.ui.OsButton
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.PageTitle
import org.opensweep.tv.ui.Pill
import org.opensweep.tv.ui.SectionLabel
import org.opensweep.tv.ui.formatAgo
import org.opensweep.tv.ui.formatBytes

private fun iconFor(name: String): Pair<ImageVector, androidx.compose.ui.graphics.Color> =
    when (name.substringAfterLast('.', "").lowercase()) {
        "mp4", "mkv", "avi", "mov", "webm", "m4v", "ts" -> Icons.Outlined.Movie to OsColors.Info
        "jpg", "jpeg", "png", "gif", "webp", "heic" -> Icons.Outlined.Image to OsColors.AccentBright
        "mp3", "flac", "wav", "m4a", "ogg", "aac" -> Icons.Outlined.AudioFile to OsColors.Warn
        "zip", "rar", "7z", "tar", "gz", "xz" -> Icons.Outlined.FolderZip to OsColors.Warn
        "apk", "apks", "xapk", "obb" -> Icons.Outlined.Android to OsColors.AccentBright
        else -> Icons.Outlined.InsertDriveFile to OsColors.Muted
    }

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
    val total = vm.largeFiles.sumOf { it.sizeBytes }

    ScreenList {
        item { PageTitle("Large files", "Files over 50 MB on internal storage and USB drives") }
        if (!canScan) {
            item {
                Notice(
                    icon = Icons.Outlined.Lock,
                    title = "Allow access to your files",
                    text = "OpenSweep only lists file names and sizes. Nothing is uploaded.",
                    actions = {
                        OsButton("Allow media access", { permLauncher.launch(SystemAccess.mediaPermissions()) }, icon = Icons.Outlined.PermMedia)
                    },
                )
            }
        } else {
            item {
                Card(Modifier.fillMaxWidth(), brush = OsColors.HeroBrush, padding = 32.dp) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        IconBadge(Icons.Outlined.Folder, size = 72.dp)
                        Spacer(Modifier.width(28.dp))
                        Column(Modifier.weight(1f)) {
                            Text(
                                when {
                                    vm.largeScanning -> "Scanning…"
                                    vm.largeScanned -> formatBytes(total)
                                    else -> "Ready to scan"
                                },
                                fontSize = 44.sp, fontWeight = FontWeight.Bold, color = OsColors.Text,
                            )
                            Caption(
                                when {
                                    vm.largeScanned && !vm.largeScanning ->
                                        "in ${vm.largeFiles.size} ${if (vm.largeFiles.size == 1) "file" else "files"} over 50 MB"
                                    else -> "Internal storage and any connected USB drive"
                                },
                            )
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        OsButton(
                            if (vm.largeScanned) "Scan again" else "Scan now",
                            vm::scanLargeFiles,
                            Modifier.focusRequester(scanFocus),
                            icon = Icons.Outlined.Search,
                        )
                        if (BuildConfig.ALL_FILES_ACCESS && !vm.hasAllFilesAccess && Build.VERSION.SDK_INT >= 30) {
                            OsButton("Include all file types", {
                                noAllFilesScreen = !SystemAccess.openAllFilesAccessSettings(context)
                            }, primary = false)
                        }
                        Spacer(Modifier.width(8.dp))
                        Pill(if (vm.hasAllFilesAccess) "All files" else "Photos, videos, music", OsColors.Muted, 14.sp)
                        Pill("USB drives", OsColors.Muted, 14.sp)
                    }
                    if (noAllFilesScreen) {
                        Caption("This TV hides that setting. Grant it once from a computer:", OsColors.Warn)
                        Text(SystemAccess.allFilesAdbCommand(context), fontSize = 14.sp, color = OsColors.AccentBright)
                    }
                }
            }
        }
        if (vm.largeScanned && vm.largeFiles.isEmpty() && !vm.largeScanning) {
            item {
                Card(Modifier.fillMaxWidth()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        IconBadge(Icons.Outlined.CheckCircle)
                        Spacer(Modifier.width(16.dp))
                        Caption("No files over 50 MB found. Nice and tidy.")
                    }
                }
            }
        }
        if (vm.largeFiles.isNotEmpty()) item { SectionLabel("Biggest first", "Select a file to delete it") }
        items(vm.largeFiles, key = { it.path + it.mediaUri }) { f ->
            val (icon, tint) = iconFor(f.name)
            val onUsb = f.volume != "Internal storage"
            ListRow(
                title = f.name,
                subtitle = "${f.path.substringBeforeLast('/')}  ·  ${formatAgo(f.modifiedMs)}",
                leading = { IconBadge(if (onUsb) Icons.Outlined.Usb else icon, tint, 48.dp) },
                trailing = {
                    Column(horizontalAlignment = Alignment.End) {
                        Text(formatBytes(f.sizeBytes), fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = OsColors.Text)
                        Text(f.volume, fontSize = 13.sp, color = OsColors.Faint)
                    }
                },
                onClick = { pendingDelete = f },
            )
        }
        item { Spacer(Modifier.height(4.dp)) }
        item { Caption("App-private folders (Android/data) are off-limits to every app since Android 11.", OsColors.Faint) }
    }

    pendingDelete?.let { f ->
        ConfirmDialog(
            title = "Delete ${f.name}?",
            message = "${formatBytes(f.sizeBytes)} on ${f.volume}\n${f.path}\n\nThis can't be undone.",
            confirmText = "Delete",
            icon = Icons.Outlined.DeleteOutline,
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
