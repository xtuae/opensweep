package org.opensweep.tv

import android.os.Bundle
import androidx.compose.foundation.Image
import androidx.compose.foundation.border
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.CleaningServices
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.HourglassEmpty
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Speed
import androidx.compose.material.icons.outlined.Storage
import androidx.compose.material.icons.outlined.VerifiedUser
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.tv.material3.Glow
import androidx.tv.material3.Icon
import org.opensweep.tv.ui.MeterBar
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.tv.material3.ClickableSurfaceDefaults
import androidx.tv.material3.Surface
import androidx.tv.material3.SurfaceDefaults
import androidx.tv.material3.Text
import kotlinx.coroutines.delay
import org.opensweep.tv.ui.MainViewModel
import org.opensweep.tv.ui.OpenSweepTheme
import org.opensweep.tv.ui.OsColors
import org.opensweep.tv.ui.formatBytes
import org.opensweep.tv.ui.screens.AboutScreen
import org.opensweep.tv.ui.screens.CachesScreen
import org.opensweep.tv.ui.screens.LargeFilesScreen
import org.opensweep.tv.ui.screens.NetworkScreen
import org.opensweep.tv.ui.screens.StorageOverviewScreen
import org.opensweep.tv.ui.screens.UnusedAppsScreen

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            OpenSweepTheme { OpenSweepApp() }
        }
    }
}

enum class Section(val title: String, val icon: ImageVector) {
    Storage("Storage", Icons.Outlined.Storage),
    Caches("Clear caches", Icons.Outlined.CleaningServices),
    Unused("Unused apps", Icons.Outlined.HourglassEmpty),
    LargeFiles("Large files", Icons.Outlined.FolderOpen),
    Network("Network", Icons.Outlined.Speed),
    About("About", Icons.Outlined.Info),
}

@Composable
fun OpenSweepApp(vm: MainViewModel = viewModel()) {
    var section by rememberSaveable { mutableStateOf(Section.Storage) }
    val firstItem = remember { FocusRequester() }

    LifecycleResumeEffect(Unit) {
        vm.onResume()
        onPauseOrDispose { }
    }
    LaunchedEffect(Unit) { runCatching { firstItem.requestFocus() } }

    Surface(
        modifier = Modifier.fillMaxSize(),
        colors = SurfaceDefaults.colors(containerColor = OsColors.Bg, contentColor = OsColors.Text),
    ) {
        Box(
            Modifier.fillMaxSize().background(
                Brush.radialGradient(
                    listOf(OsColors.Accent.copy(alpha = 0.10f), Color.Transparent),
                    center = Offset(1400f, -200f),
                    radius = 1400f,
                ),
            ),
        ) {
            Row(Modifier.fillMaxSize()) {
                Sidebar(section, onSelect = { section = it }, firstItem = firstItem, vm = vm)
                Box(Modifier.weight(1f).fillMaxHeight()) {
                    when (section) {
                        Section.Storage -> StorageOverviewScreen(vm)
                        Section.Caches -> CachesScreen(vm)
                        Section.Unused -> UnusedAppsScreen(vm)
                        Section.LargeFiles -> LargeFilesScreen(vm)
                        Section.Network -> NetworkScreen(vm)
                        Section.About -> AboutScreen()
                    }
                    StatusToast(vm)
                }
            }
        }
    }
}

@Composable
private fun Sidebar(selected: Section, onSelect: (Section) -> Unit, firstItem: FocusRequester, vm: MainViewModel) {
    Column(
        Modifier
            .width(272.dp)
            .fillMaxHeight()
            .background(OsColors.BgRaised.copy(alpha = 0.85f))
            .padding(start = 28.dp, end = 18.dp, top = 32.dp, bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(Modifier.padding(start = 8.dp, bottom = 28.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(44.dp).background(
                    Brush.linearGradient(listOf(OsColors.AccentBright, OsColors.Accent)),
                    RoundedCornerShape(13.dp),
                ),
                contentAlignment = Alignment.Center,
            ) {
                Image(painterResource(R.drawable.ic_mark), contentDescription = null, modifier = Modifier.size(44.dp))
            }
            Spacer(Modifier.width(14.dp))
            Column {
                Text("OpenSweep", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
                Text("for Android TV", fontSize = 13.sp, color = OsColors.Faint)
            }
        }
        Section.entries.forEachIndexed { i, s ->
            NavItem(
                section = s,
                selected = s == selected,
                onClick = { onSelect(s) },
                modifier = if (i == 0) Modifier.focusRequester(firstItem) else Modifier,
            )
        }
        Spacer(Modifier.weight(1f))
        vm.storage?.let { st ->
            Column(Modifier.padding(horizontal = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("${formatBytes(st.freeBytes)} free of ${formatBytes(st.totalBytes)}", fontSize = 14.sp, color = OsColors.Muted)
                MeterBar(st.usedBytes.toFloat() / st.totalBytes.coerceAtLeast(1), height = 6.dp)
            }
            Spacer(Modifier.height(16.dp))
        }
        Row(Modifier.padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.VerifiedUser, contentDescription = null, tint = OsColors.Faint, modifier = Modifier.size(16.dp))
            Spacer(Modifier.width(8.dp))
            Text("Free · open source · no ads", fontSize = 13.sp, color = OsColors.Faint)
        }
    }
}

@Composable
private fun NavItem(section: Section, selected: Boolean, onClick: () -> Unit, modifier: Modifier) {
    val shape = RoundedCornerShape(14.dp)
    Surface(
        onClick = onClick,
        modifier = modifier.fillMaxWidth(),
        shape = ClickableSurfaceDefaults.shape(shape),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (selected) OsColors.AccentSoft else Color.Transparent,
            contentColor = if (selected) OsColors.AccentBright else OsColors.Muted,
            focusedContainerColor = OsColors.Accent,
            focusedContentColor = Color.White,
        ),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f),
        glow = ClickableSurfaceDefaults.glow(focusedGlow = Glow(OsColors.Accent.copy(alpha = 0.45f), 14.dp)),
    ) {
        Row(
            Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(section.icon, contentDescription = null, modifier = Modifier.size(24.dp))
            Spacer(Modifier.width(16.dp))
            Text(section.title, fontSize = 18.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium)
        }
    }
}

@Composable
private fun StatusToast(vm: MainViewModel) {
    val msg = vm.status ?: return
    LaunchedEffect(msg) {
        delay(4_000)
        vm.status = null
    }
    Box(Modifier.fillMaxSize().padding(36.dp), contentAlignment = Alignment.BottomCenter) {
        Row(
            Modifier
                .clip(RoundedCornerShape(16.dp))
                .background(OsColors.SurfaceHi)
                .border(1.dp, OsColors.Hairline, RoundedCornerShape(16.dp))
                .padding(horizontal = 24.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Outlined.CheckCircle, contentDescription = null, tint = OsColors.AccentBright, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(12.dp))
            Text(msg, color = OsColors.Text, fontSize = 17.sp)
        }
    }
}
