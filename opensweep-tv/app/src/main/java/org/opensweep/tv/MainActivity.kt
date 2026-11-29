package org.opensweep.tv

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.BorderStroke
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
import androidx.compose.foundation.shape.CircleShape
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
import androidx.tv.material3.Border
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

enum class Section(val title: String, val glyph: String) {
    Storage("Storage", "▤"),
    Caches("Clear caches", "✦"),
    Unused("Unused apps", "◷"),
    LargeFiles("Large files", "▣"),
    Network("Network", "≋"),
    About("About", "ⓘ"),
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

@Composable
private fun Sidebar(selected: Section, onSelect: (Section) -> Unit, firstItem: FocusRequester, vm: MainViewModel) {
    Column(
        Modifier
            .width(272.dp)
            .fillMaxHeight()
            .background(OsColors.Surface)
            .padding(horizontal = 16.dp, vertical = 28.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(Modifier.padding(start = 12.dp, bottom = 24.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(14.dp).background(OsColors.Accent, CircleShape))
            Spacer(Modifier.width(10.dp))
            Text("OpenSweep", fontSize = 24.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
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
        vm.storage?.let {
            Text(
                "${formatBytes(it.freeBytes)} free",
                fontSize = 14.sp,
                color = OsColors.Muted,
                modifier = Modifier.padding(start = 12.dp),
            )
        }
        Text(
            "Free & open source · no ads",
            fontSize = 13.sp,
            color = OsColors.Muted,
            modifier = Modifier.padding(start = 12.dp),
        )
    }
}

@Composable
private fun NavItem(section: Section, selected: Boolean, onClick: () -> Unit, modifier: Modifier) {
    val shape = RoundedCornerShape(12.dp)
    Surface(
        onClick = onClick,
        modifier = modifier.fillMaxWidth(),
        shape = ClickableSurfaceDefaults.shape(shape),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (selected) OsColors.Accent.copy(alpha = 0.22f) else Color.Transparent,
            contentColor = if (selected) OsColors.AccentBright else OsColors.Text,
            focusedContainerColor = OsColors.Accent,
            focusedContentColor = Color.White,
        ),
        border = ClickableSurfaceDefaults.border(
            focusedBorder = Border(BorderStroke(2.dp, Color.White), shape = shape),
        ),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f),
    ) {
        Row(
            Modifier.padding(horizontal = 14.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(section.glyph, fontSize = 20.sp, modifier = Modifier.width(30.dp))
            Text(section.title, fontSize = 19.sp, fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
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
    Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.BottomCenter) {
        Text(
            msg,
            color = OsColors.Text,
            fontSize = 17.sp,
            modifier = Modifier
                .background(OsColors.SurfaceHi, RoundedCornerShape(12.dp))
                .padding(horizontal = 24.dp, vertical = 14.dp),
        )
    }
    Spacer(Modifier.height(0.dp))
}
