package org.opensweep.tv.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.darkColorScheme

/** Same dark-green palette as the OpenSweep desktop app, with extra depth steps for TV. */
object OsColors {
    val Bg = Color(0xFF07110D)
    val BgRaised = Color(0xFF0B1712)
    val Surface = Color(0xFF12241C)
    val SurfaceHi = Color(0xFF1B3529)
    val Hairline = Color(0x14FFFFFF)
    val Accent = Color(0xFF10A56C)
    val AccentBright = Color(0xFF2BD38E)
    val AccentSoft = Color(0x2610A56C)
    val Text = Color(0xFFE6F2EC)
    val Muted = Color(0xFF9BB5A8)
    val Faint = Color(0xFF6E8A7D)
    val Warn = Color(0xFFE0B341)
    val Danger = Color(0xFFE5645B)
    val Info = Color(0xFF5AB4E5)

    val CardBrush = Brush.verticalGradient(listOf(Color(0xFF15291F), Color(0xFF10201A)))
    val HeroBrush = Brush.linearGradient(listOf(Color(0xFF173A2B), Color(0xFF0F231A)))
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
