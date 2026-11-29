package org.opensweep.tv.ui

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.darkColorScheme

/** Same palette as the OpenSweep desktop app's dark theme: warm neutrals with a blue accent. */
object OsColors {
    val Bg = Color(0xFF141412)          // desktop --paper
    val BgRaised = Color(0xFF181816)    // --sheet
    val Surface = Color(0xFF1B1B18)     // --paper-2
    val SurfaceHi = Color(0xFF262622)
    val Hairline = Color(0xFF2C2B27)    // --rule
    val Accent = Color(0xFF3347F5)      // brand blue (--accent, light theme)
    val AccentBright = Color(0xFF8394FF) // --accent, dark theme
    val AccentSoft = Color(0xFF1F2550)  // --accent-soft
    val Text = Color(0xFFECEBE6)        // --ink
    val Muted = Color(0xFFA3A198)       // --ink-2
    val Faint = Color(0xFF6E6C65)       // --ink-3
    val Warn = Color(0xFFE0A23A)        // --warn, lifted for dark backgrounds
    val Danger = Color(0xFFFF6B4A)      // --danger
    val Ok = Color(0xFF4FAE7B)          // --ok, lifted for dark backgrounds
    val Info = Color(0xFFB4BCFF)

    val CardBrush = Brush.verticalGradient(listOf(Color(0xFF1D1D1A), Color(0xFF181816)))
    val HeroBrush = Brush.linearGradient(listOf(Color(0xFF1F2550), Color(0xFF181816)))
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
