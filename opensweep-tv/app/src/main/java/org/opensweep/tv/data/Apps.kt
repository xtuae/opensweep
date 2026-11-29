package org.opensweep.tv.data

import android.app.usage.StorageStatsManager
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.drawable.Drawable
import android.os.Process
import android.os.storage.StorageManager
import java.io.File

data class DeviceStorage(val totalBytes: Long, val freeBytes: Long) {
    val usedBytes: Long get() = totalBytes - freeBytes
}

data class AppInfo(
    val packageName: String,
    val label: String,
    val icon: Drawable?,
    val isSystem: Boolean,
    /** APK + code size; null without Usage Access. */
    val appBytes: Long?,
    val dataBytes: Long?,
    val cacheBytes: Long?,
    /** Epoch ms of last foreground use, 0 = no use recorded; null without Usage Access. */
    val lastUsedMs: Long?,
    val installedMs: Long,
) {
    val totalBytes: Long? get() = if (appBytes == null || dataBytes == null) null else appBytes + dataBytes
}

/** Reads app and storage info. All calls block; run them off the main thread. */
class AppRepository(private val context: Context) {
    private val pm = context.packageManager

    fun deviceStorage(): DeviceStorage {
        val stats = context.getSystemService(StorageStatsManager::class.java)
        return try {
            DeviceStorage(
                stats.getTotalBytes(StorageManager.UUID_DEFAULT),
                stats.getFreeBytes(StorageManager.UUID_DEFAULT),
            )
        } catch (_: Exception) {
            val dir = context.filesDir
            DeviceStorage(dir.totalSpace, dir.usableSpace)
        }
    }

    /**
     * Apps visible to us (see <queries> in the manifest), with sizes and last-used times when
     * Usage Access is granted.
     */
    fun installedApps(): List<AppInfo> {
        val usage = SystemAccess.hasUsageAccess(context)
        val lastUsed = if (usage) lastUsedTimes() else emptyMap()
        val stats = context.getSystemService(StorageStatsManager::class.java)
        val user = Process.myUserHandle()

        @Suppress("DEPRECATION")
        val apps = pm.getInstalledApplications(0)
        return apps.map { ai ->
            val sizes = try {
                if (usage || ai.packageName == context.packageName) {
                    stats.queryStatsForPackage(ai.storageUuid, ai.packageName, user)
                } else null
            } catch (_: Exception) {
                null
            }
            AppInfo(
                packageName = ai.packageName,
                label = ai.loadLabel(pm).toString(),
                icon = runCatching { ai.loadIcon(pm) }.getOrNull(),
                isSystem = ai.flags and ApplicationInfo.FLAG_SYSTEM != 0,
                appBytes = sizes?.appBytes,
                dataBytes = sizes?.dataBytes,
                cacheBytes = sizes?.cacheBytes,
                lastUsedMs = if (usage) lastUsed[ai.packageName] ?: 0L else null,
                installedMs = runCatching { pm.getPackageInfo(ai.packageName, 0).firstInstallTime }.getOrDefault(0L),
            )
        }
    }

    /** True if the system lets the user uninstall this app (user-installed, not us). */
    fun isUninstallable(app: AppInfo): Boolean =
        !app.isSystem && app.packageName != context.packageName

    /** Launchable by the user from a home screen (phone or TV launcher). */
    fun isLaunchable(packageName: String): Boolean =
        pm.getLeanbackLaunchIntentForPackage(packageName) != null ||
            pm.getLaunchIntentForPackage(packageName) != null

    /**
     * Last foreground use per package. Android keeps daily stats ~1 week, weekly ~1 month,
     * monthly ~6 months and yearly ~2 years, so we merge the coarse and fine buckets.
     */
    private fun lastUsedTimes(): Map<String, Long> {
        val usm = context.getSystemService(UsageStatsManager::class.java)
        val now = System.currentTimeMillis()
        val result = HashMap<String, Long>()
        for (interval in listOf(UsageStatsManager.INTERVAL_YEARLY, UsageStatsManager.INTERVAL_DAILY)) {
            val begin = now - if (interval == UsageStatsManager.INTERVAL_YEARLY) 2 * 365L * DAY else 8 * DAY
            usm.queryUsageStats(interval, begin, now).orEmpty().forEach { s ->
                if (s.lastTimeUsed > 0 && s.totalTimeInForeground > 0) {
                    result.merge(s.packageName, s.lastTimeUsed, ::maxOf)
                }
            }
        }
        return result
    }

    /** Deletes OpenSweep's own cache. Returns bytes freed. This is the only cache an app may clear directly. */
    fun clearOwnCache(): Long {
        var freed = 0L
        for (dir in listOfNotNull(context.cacheDir, context.externalCacheDir, context.codeCacheDir)) {
            dir.listFiles()?.forEach { child ->
                val size = child.walkBottomUp().filter(File::isFile).sumOf(File::length)
                if (child.deleteRecursively()) freed += size
            }
        }
        return freed
    }

    fun ownCacheBytes(): Long = listOfNotNull(context.cacheDir, context.externalCacheDir, context.codeCacheDir)
        .sumOf { d -> d.walkBottomUp().filter(File::isFile).sumOf(File::length) }

    companion object {
        const val DAY = 24L * 60 * 60 * 1000
    }
}

@Suppress("unused")
private fun PackageManager.safeLabel(pkg: String): String =
    runCatching { getApplicationLabel(getApplicationInfo(pkg, 0)).toString() }.getOrDefault(pkg)
