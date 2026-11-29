package org.opensweep.tv.data

import android.Manifest
import android.app.AppOpsManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Process
import android.os.storage.StorageManager
import android.provider.Settings
import org.opensweep.tv.BuildConfig

/** Permission checks and system-screen shortcuts. Nothing here changes settings by itself. */
object SystemAccess {

    fun hasUsageAccess(context: Context): Boolean {
        val ops = context.getSystemService(AppOpsManager::class.java)
        val mode = if (Build.VERSION.SDK_INT >= 29) {
            ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
        } else {
            @Suppress("DEPRECATION")
            ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
        }
        return if (mode == AppOpsManager.MODE_DEFAULT) {
            context.checkSelfPermission(Manifest.permission.PACKAGE_USAGE_STATS) == PackageManager.PERMISSION_GRANTED
        } else {
            mode == AppOpsManager.MODE_ALLOWED
        }
    }

    /** adb fallback for TVs whose Settings app hides the Usage Access screen. */
    fun usageAccessAdbCommand(context: Context) =
        "adb shell appops set ${context.packageName} GET_USAGE_STATS allow"

    fun openUsageAccessSettings(context: Context): Boolean = launchFirst(
        context,
        Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS, Uri.parse("package:${context.packageName}")),
        Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS),
    )

    /** Runtime permissions needed to list media files through MediaStore. */
    fun mediaPermissions(): Array<String> = if (Build.VERSION.SDK_INT >= 33) {
        arrayOf(
            Manifest.permission.READ_MEDIA_VIDEO,
            Manifest.permission.READ_MEDIA_IMAGES,
            Manifest.permission.READ_MEDIA_AUDIO,
        )
    } else {
        arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
    }

    fun hasMediaAccess(context: Context): Boolean =
        mediaPermissions().any { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    /** True when the app may walk every folder (All files access on 11+, legacy storage before). */
    fun hasAllFilesAccess(context: Context): Boolean = when {
        !BuildConfig.ALL_FILES_ACCESS -> false
        Build.VERSION.SDK_INT >= 30 -> Environment.isExternalStorageManager()
        else -> context.checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE) ==
            PackageManager.PERMISSION_GRANTED
    }

    fun allFilesAdbCommand(context: Context) =
        "adb shell appops set --uid ${context.packageName} MANAGE_EXTERNAL_STORAGE allow"

    fun openAllFilesAccessSettings(context: Context): Boolean =
        Build.VERSION.SDK_INT >= 30 && launchFirst(
            context,
            Intent(
                Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                Uri.parse("package:${context.packageName}"),
            ),
            Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION),
        )

    /** The system "Free up space" screen, with fallbacks for TVs that don't have it. */
    fun openFreeUpSpace(context: Context): Boolean = launchFirst(
        context,
        Intent(StorageManager.ACTION_MANAGE_STORAGE),
        Intent(Settings.ACTION_INTERNAL_STORAGE_SETTINGS),
        Intent(Settings.ACTION_MANAGE_APPLICATIONS_SETTINGS),
        Intent(Settings.ACTION_SETTINGS),
    )

    /** System App info page, where "Clear cache" and "Clear data" live. */
    fun openAppInfo(context: Context, packageName: String): Boolean = launchFirst(
        context,
        Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")),
    )

    /** System uninstall dialog. The user confirms there; we never uninstall silently. */
    fun requestUninstall(context: Context, packageName: String): Boolean = launchFirst(
        context,
        Intent(Intent.ACTION_DELETE, Uri.parse("package:$packageName")),
    )

    fun launchFirst(context: Context, vararg intents: Intent): Boolean {
        for (intent in intents) {
            try {
                context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                return true
            } catch (_: ActivityNotFoundException) {
            } catch (_: SecurityException) {
            }
        }
        return false
    }
}
