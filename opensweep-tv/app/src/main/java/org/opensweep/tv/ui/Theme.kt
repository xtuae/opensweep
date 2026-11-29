package org.opensweep.tv.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.darkColorScheme

/** Same dark-green palette as the OpenSweep desktop app. */
object OsColors {
    val Bg = Color(0xFF0B1712)
    val Surface = Color(0xFF12241C)
    val SurfaceHi = Color(0xFF1B3529)
    val Accent = Color(0xFF10A56C)
    val AccentBright = Color(0xFF2BD38E)
    val Text = Color(0xFFE6F2EC)
    val Muted = Color(0xFF9BB5A8)
    val Warn = Color(0xFFE0B341)
    val Danger = Color(0xFFE5645B)
}

@Composable
fun OpenSweepTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = OsColors.Accent,
            onPrimary = Color.White,
            secondary = OsColors.AccentBright,
            background = OsColors.Bg,
            onBackground = OsColors.Text,
            surface = OsColors.Surface,
            onSurface = OsColors.Text,
            surfaceVariant = OsColors.SurfaceHi,
            onSurfaceVariant = OsColors.Muted,
            error = OsColors.Danger,
        ),
        content = content,
    )
}
