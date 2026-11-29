package org.opensweep.tv.ui

import android.graphics.drawable.Drawable
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.core.graphics.drawable.toBitmap
import androidx.tv.material3.Border
import androidx.tv.material3.Button
import androidx.tv.material3.ButtonDefaults
import androidx.tv.material3.ClickableSurfaceDefaults
import androidx.tv.material3.Glow
import androidx.tv.material3.Icon
import androidx.tv.material3.Surface
import androidx.tv.material3.Text

val CardShape = RoundedCornerShape(20.dp)
private val RowShape = RoundedCornerShape(16.dp)

// ---------- Text ----------

@Composable
fun PageTitle(title: String, subtitle: String) {
    Column(Modifier.padding(bottom = 4.dp)) {
        Text(title, fontSize = 32.sp, fontWeight = FontWeight.Bold, color = OsColors.Text, letterSpacing = (-0.5).sp)
        Spacer(Modifier.height(4.dp))
        Text(subtitle, fontSize = 16.sp, color = OsColors.Muted)
    }
}

@Composable
fun SectionLabel(text: String, trailing: String? = null) {
    Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text.uppercase(), fontSize = 13.sp, letterSpacing = 1.6.sp, fontWeight = FontWeight.SemiBold, color = OsColors.Faint)
        if (trailing != null) {
            Spacer(Modifier.weight(1f))
            Text(trailing, fontSize = 13.sp, color = OsColors.Faint)
        }
    }
}

@Composable
fun Body(text: String, color: Color = OsColors.Text, size: Int = 16, weight: FontWeight = FontWeight.Normal) {
    Text(text, fontSize = size.sp, color = color, lineHeight = (size * 1.4).sp, fontWeight = weight)
}

@Composable
fun Caption(text: String, color: Color = OsColors.Muted) {
    Text(text, fontSize = 14.sp, color = color, lineHeight = 20.sp)
}

// ---------- Containers ----------

/** Non-focusable card. */
@Composable
fun Card(
    modifier: Modifier = Modifier,
    brush: Brush = OsColors.CardBrush,
    padding: Dp = 24.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    Column(
        modifier
            .clip(CardShape)
            .background(brush)
            .border(1.dp, OsColors.Hairline, CardShape)
            .padding(padding),
        verticalArrangement = Arrangement.spacedBy(10.dp),
        content = content,
    )
}

/** Compact banner for a missing permission or a notice. */
@Composable
fun Notice(
    icon: ImageVector,
    title: String,
    text: String,
    tint: Color = OsColors.Warn,
    modifier: Modifier = Modifier,
    actions: @Composable RowScope.() -> Unit = {},
    footer: @Composable ColumnScope.() -> Unit = {},
) {
    Card(modifier.fillMaxWidth(), brush = Brush.horizontalGradient(listOf(tint.copy(alpha = 0.14f), OsColors.Surface))) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(icon, tint, size = 52.dp)
            Spacer(Modifier.width(20.dp))
            Column(Modifier.weight(1f)) {
                Body(title, size = 19, weight = FontWeight.SemiBold)
                Spacer(Modifier.height(2.dp))
                Caption(text)
            }
            Spacer(Modifier.width(20.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), content = actions)
        }
        footer()
    }
}

// ---------- Icons ----------

@Composable
fun IconBadge(icon: ImageVector, tint: Color = OsColors.AccentBright, size: Dp = 44.dp) {
    Box(
        Modifier.size(size).background(tint.copy(alpha = 0.16f), RoundedCornerShape(size / 3.5f)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(size * 0.52f))
    }
}

@Composable
fun AppIcon(drawable: Drawable?, size: Dp = 48.dp) {
    val bitmap = remember(drawable) {
        runCatching { drawable?.toBitmap(128, 128)?.asImageBitmap() }.getOrNull()
    }
    Box(Modifier.size(size), contentAlignment = Alignment.Center) {
        if (bitmap != null) Image(bitmap, contentDescription = null, modifier = Modifier.size(size))
        else Box(Modifier.size(size).background(OsColors.SurfaceHi, RoundedCornerShape(12.dp)))
    }
}

// ---------- Buttons & rows ----------

@Composable
fun OsButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    primary: Boolean = true,
) {
    Button(
        onClick = onClick,
        modifier = modifier,
        colors = ButtonDefaults.colors(
            containerColor = if (primary) OsColors.Accent else OsColors.SurfaceHi,
            contentColor = Color.White,
            focusedContainerColor = if (primary) OsColors.AccentBright else OsColors.Text,
            focusedContentColor = OsColors.Bg,
        ),
        scale = ButtonDefaults.scale(focusedScale = 1.06f),
        glow = ButtonDefaults.glow(focusedGlow = Glow(OsColors.Accent.copy(alpha = 0.5f), 12.dp)),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 22.dp, vertical = 12.dp),
    ) {
        if (icon != null) {
            Icon(icon, contentDescription = null, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(10.dp))
        }
        Text(text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
    }
}

/** Focusable list row. On TV every row must be focusable, or the D-pad can't scroll to it. */
@Composable
fun ListRow(
    title: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
    bar: Float? = null,
    barColor: Color = OsColors.AccentBright,
) {
    Surface(
        onClick = onClick,
        modifier = modifier.fillMaxWidth(),
        shape = ClickableSurfaceDefaults.shape(RowShape),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = OsColors.BgRaised,
            contentColor = OsColors.Text,
            focusedContainerColor = OsColors.SurfaceHi,
            focusedContentColor = OsColors.Text,
        ),
        border = ClickableSurfaceDefaults.border(
            border = Border(BorderStroke(1.dp, OsColors.Hairline), shape = RowShape),
            focusedBorder = Border(BorderStroke(2.dp, OsColors.AccentBright), shape = RowShape),
        ),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.015f),
        glow = ClickableSurfaceDefaults.glow(focusedGlow = Glow(OsColors.Accent.copy(alpha = 0.35f), 10.dp)),
    ) {
        Row(Modifier.padding(horizontal = 20.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            if (leading != null) {
                leading()
                Spacer(Modifier.width(18.dp))
            }
            Column(Modifier.weight(1f)) {
                Text(title, fontSize = 18.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (subtitle != null) {
                    Spacer(Modifier.height(2.dp))
                    Text(subtitle, fontSize = 14.sp, color = OsColors.Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                if (bar != null) {
                    Spacer(Modifier.height(8.dp))
                    MeterBar(bar, barColor, height = 4.dp)
                }
            }
            if (trailing != null) {
                Spacer(Modifier.width(20.dp))
                trailing()
            }
        }
    }
}

@Composable
fun Pill(text: String, color: Color = OsColors.AccentBright, size: TextUnit = 16.sp) {
    Box(
        Modifier.background(color.copy(alpha = 0.14f), CircleShape).padding(horizontal = 14.dp, vertical = 6.dp),
    ) {
        Text(text, fontSize = size, fontWeight = FontWeight.SemiBold, color = color)
    }
}

// ---------- Data viz ----------

@Composable
fun MeterBar(fraction: Float, color: Color = OsColors.AccentBright, height: Dp = 10.dp) {
    val shape = RoundedCornerShape(height)
    Box(Modifier.fillMaxWidth().height(height).background(Color(0x14FFFFFF), shape)) {
        if (fraction > 0f) {
            Box(
                Modifier.fillMaxWidth(fraction.coerceIn(0.01f, 1f)).fillMaxHeight()
                    .background(Brush.horizontalGradient(listOf(color, color.copy(alpha = 0.75f))), shape),
            )
        }
    }
}

/** Horizontal bar split into coloured segments (fractions should add up to ≤ 1). */
@Composable
fun SegmentedBar(segments: List<Pair<Float, Color>>, height: Dp = 14.dp) {
    val shape = RoundedCornerShape(height)
    Row(Modifier.fillMaxWidth().height(height).clip(shape).background(Color(0x14FFFFFF))) {
        segments.filter { it.first > 0f }.forEach { (f, c) ->
            Box(Modifier.weight(f.coerceAtLeast(0.005f)).fillMaxHeight().background(c))
        }
        val rest = 1f - segments.sumOf { it.first.toDouble() }.toFloat()
        if (rest > 0.001f) Spacer(Modifier.weight(rest))
    }
}

@Composable
fun LegendDot(color: Color, label: String, value: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(12.dp).background(color, CircleShape))
        Spacer(Modifier.width(10.dp))
        Column {
            Text(value, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = OsColors.Text)
            Text(label, fontSize = 13.sp, color = OsColors.Muted)
        }
    }
}

/** Circular gauge; [content] is drawn in the middle. */
@Composable
fun RingGauge(
    fraction: Float,
    modifier: Modifier = Modifier,
    size: Dp = 180.dp,
    stroke: Dp = 16.dp,
    color: Color = OsColors.AccentBright,
    content: @Composable BoxScope.() -> Unit,
) {
    Box(modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val s = stroke.toPx()
            val arcSize = Size(this.size.width - s, this.size.height - s)
            val topLeft = Offset(s / 2, s / 2)
            drawArc(Color(0x1AFFFFFF), 0f, 360f, false, topLeft, arcSize, style = Stroke(s))
            drawArc(
                Brush.sweepGradient(listOf(color.copy(alpha = 0.7f), color, color.copy(alpha = 0.7f))),
                -90f, 360f * fraction.coerceIn(0f, 1f), false, topLeft, arcSize,
                style = Stroke(s, cap = StrokeCap.Round),
            )
        }
        content()
    }
}

/** Big number tile used on the Network screen and in hero cards. */
@Composable
fun StatTile(
    icon: ImageVector,
    value: String,
    unit: String,
    label: String,
    modifier: Modifier = Modifier,
    tint: Color = OsColors.AccentBright,
    active: Boolean = false,
) {
    Column(
        modifier
            .clip(CardShape)
            .background(if (active) OsColors.HeroBrush else OsColors.CardBrush)
            .border(if (active) 2.dp else 1.dp, if (active) OsColors.Accent else OsColors.Hairline, CardShape)
            .padding(horizontal = 20.dp, vertical = 20.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(8.dp))
            Text(label, fontSize = 15.sp, color = OsColors.Muted, maxLines = 1, softWrap = false)
        }
        Spacer(Modifier.height(10.dp))
        Row(verticalAlignment = Alignment.Bottom) {
            val empty = value == "–"
            Text(
                value, fontSize = 44.sp, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false,
                color = if (empty) OsColors.Faint.copy(alpha = 0.5f) else OsColors.Text, letterSpacing = (-1).sp,
            )
            Spacer(Modifier.width(6.dp))
            Text(unit, fontSize = 17.sp, color = OsColors.Muted, modifier = Modifier.padding(bottom = 9.dp))
        }
    }
}

// ---------- Dialog ----------

/** Confirmation dialog. "Cancel" gets focus first, so an accidental OK press never deletes anything. */
@Composable
fun ConfirmDialog(
    title: String,
    message: String,
    confirmText: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
    icon: ImageVector? = null,
) {
    val cancelFocus = remember { FocusRequester() }
    Dialog(onDismissRequest = onDismiss) {
        Column(
            Modifier.widthIn(max = 620.dp)
                .clip(CardShape)
                .background(OsColors.Surface)
                .border(1.dp, OsColors.Hairline, CardShape)
                .padding(32.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            if (icon != null) IconBadge(icon, OsColors.Danger, 56.dp)
            Text(title, fontSize = 26.sp, fontWeight = FontWeight.Bold, color = OsColors.Text)
            Body(message, OsColors.Muted)
            Spacer(Modifier.height(4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                OsButton("Cancel", onDismiss, Modifier.focusRequester(cancelFocus), primary = false)
                OsButton(confirmText, onConfirm)
            }
        }
    }
    LaunchedEffect(Unit) { runCatching { cancelFocus.requestFocus() } }
}
