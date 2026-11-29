package org.opensweep.tv.ui

import java.util.Locale
import kotlin.math.abs

fun formatBytes(bytes: Long?): String {
    if (bytes == null) return "—"
    val b = abs(bytes).toDouble()
    val (v, unit) = when {
        b >= 1e12 -> b / 1e12 to "TB"
        b >= 1e9 -> b / 1e9 to "GB"
        b >= 1e6 -> b / 1e6 to "MB"
        b >= 1e3 -> b / 1e3 to "KB"
        else -> return "$bytes B"
    }
    return String.format(Locale.US, if (v >= 100) "%.0f %s" else "%.1f %s", v, unit)
}

fun formatAgo(epochMs: Long, now: Long = System.currentTimeMillis()): String {
    val days = (now - epochMs) / 86_400_000L
    return when {
        days < 1 -> "today"
        days < 2 -> "yesterday"
        days < 60 -> "$days days ago"
        days < 730 -> "${days / 30} months ago"
        else -> "${days / 365} years ago"
    }
}

fun fmt0(v: Double) = String.format(Locale.US, "%.0f", v)
fun fmt1(v: Double) = String.format(Locale.US, "%.1f", v)
