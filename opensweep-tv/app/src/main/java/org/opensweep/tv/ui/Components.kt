package org.opensweep.tv.ui

import android.graphics.drawable.Drawable
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.core.graphics.drawable.toBitmap
import androidx.tv.material3.Border
import androidx.tv.material3.Button
import androidx.tv.material3.ButtonDefaults
import androidx.tv.material3.ClickableSurfaceDefaults
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.Surface
import androidx.tv.material3.Text

private val RowShape = RoundedCornerShape(12.dp)
private val PanelShape = RoundedCornerShape(16.dp)

@Composable
fun OsButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = true,
    enabled: Boolean = true,
) {
    Button(
        onClick = onClick,
        modifier = modifier,
        enabled = enabled,
        colors = ButtonDefaults.colors(
            containerColor = if (primary) OsColors.Accent else OsColors.SurfaceHi,
            contentColor = Color.White,
            focusedContainerColor = if (primary) OsColors.AccentBright else OsColors.Text,
            focusedContentColor = OsColors.Bg,
            disabledContainerColor = OsColors.Surface,
            disabledContentColor = OsColors.Muted,
        ),
        scale = ButtonDefaults.scale(focusedScale = 1.06f),
        border = ButtonDefaults.border(
            focusedBorder = Border(BorderStroke(2.dp, Color.White)),
        ),
    ) {
        Text(text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
    }
}

/** Focusable list row: on TV every row must be focusable, or the D-pad can't scroll to it. */
@Composable
fun ListRow(
    title: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    trailing: String? = null,
    trailingColor: Color = OsColors.Text,
    icon: Drawable? = null,
    bar: Float? = null,
) {
    Surface(
        onClick = onClick,
        modifier = modifier.fillMaxWidth(),
        shape = ClickableSurfaceDefaults.shape(RowShape),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = OsColors.Surface,
            contentColor = OsColors.Text,
            focusedContainerColor = OsColors.SurfaceHi,
            focusedContentColor = OsColors.Text,
        ),
        border = ClickableSurfaceDefaults.border(
            focusedBorder = Border(BorderStroke(2.dp, OsColors.Accent), shape = RowShape),
        ),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f),
    ) {
        Row(
            Modifier.padding(horizontal = 18.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (icon != null) {
                AppIcon(icon)
                Spacer(Modifier.width(16.dp))
            }
            Column(Modifier.weight(1f)) {
                Text(title, fontSize = 18.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (subtitle != null) {
                    Text(subtitle, fontSize = 14.sp, color = OsColors.Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                if (bar != null) {
                    Spacer(Modifier.height(6.dp))
                    MeterBar(bar, height = 6)
                }
            }
            if (trailing != null) {
                Spacer(Modifier.width(16.dp))
                Text(trailing, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = trailingColor)
            }
        }
    }
}

@Composable
fun AppIcon(drawable: Drawable) {
    val bitmap = remember(drawable) {
        runCatching { drawable.toBitmap(96, 96).asImageBitmap() }.getOrNull()
    }
    if (bitmap != null) Image(bitmap, contentDescription = null, modifier = Modifier.size(44.dp))
    else Box(Modifier.size(44.dp))
}

/** Non-focusable information panel. */
@Composable
fun Panel(modifier: Modifier = Modifier, accent: Color? = null, content: @Composable ColumnScope.() -> Unit) {
    Row(modifier.fillMaxWidth().height(IntrinsicSize.Min).background(OsColors.Surface, PanelShape)) {
        if (accent != null) {
            Box(Modifier.width(5.dp).fillMaxHeight().background(accent, RoundedCornerShape(topStart = 16.dp, bottomStart = 16.dp)))
        }
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

@Composable
fun MeterBar(fraction: Float, color: Color = OsColors.Accent, height: Int = 12) {
    val shape = RoundedCornerShape(height.dp)
    Box(Modifier.fillMaxWidth().height(height.dp).background(OsColors.SurfaceHi, shape)) {
        Box(
            Modifier.fillMaxWidth(fraction.coerceIn(0f, 1f)).fillMaxHeight().background(color, shape),
        )
    }
}

@Composable
fun ScreenHeader(title: String, subtitle: String) {
    Column(Modifier.padding(bottom = 8.dp)) {
        Text(title, fontSize = 34.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
        Spacer(Modifier.height(4.dp))
        Text(subtitle, fontSize = 17.sp, color = OsColors.Muted)
    }
}

@Composable
fun Body(text: String, color: Color = OsColors.Text, size: Int = 16) {
    Text(text, fontSize = size.sp, color = color, lineHeight = (size * 1.4).sp)
}

@Composable
fun Label(text: String) {
    Text(text.uppercase(), fontSize = 13.sp, letterSpacing = 1.5.sp, color = OsColors.Muted, fontWeight = FontWeight.SemiBold)
}

@Composable
fun BigStat(value: String, unit: String, label: String, modifier: Modifier = Modifier) {
    Column(modifier) {
        Row(verticalAlignment = Alignment.Bottom) {
            Text(value, fontSize = 44.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
            Spacer(Modifier.width(6.dp))
            Text(unit, fontSize = 18.sp, color = OsColors.Muted, modifier = Modifier.padding(bottom = 8.dp))
        }
        Text(label, fontSize = 14.sp, color = OsColors.Muted)
    }
}

/** Confirmation dialog. "Cancel" gets focus first, so an accidental OK press never deletes anything. */
@Composable
fun ConfirmDialog(
    title: String,
    message: String,
    confirmText: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val cancelFocus = remember { FocusRequester() }
    Dialog(onDismissRequest = onDismiss) {
        Column(
            Modifier.width(560.dp).background(OsColors.SurfaceHi, PanelShape).padding(28.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Text(title, fontSize = 24.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
            Body(message, OsColors.Muted)
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                OsButton("Cancel", onDismiss, Modifier.focusRequester(cancelFocus), primary = false)
                OsButton(confirmText, onConfirm)
            }
        }
    }
    LaunchedEffect(Unit) { runCatching { cancelFocus.requestFocus() } }
}

@Composable
fun MaterialHint(text: String) {
    Text(text, style = MaterialTheme.typography.bodySmall, color = OsColors.Muted)
}
