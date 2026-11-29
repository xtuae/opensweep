package org.opensweep.tv.data

import android.content.ContentUris
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.storage.StorageManager
import android.provider.MediaStore
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import java.io.File
import java.util.PriorityQueue

data class LargeFile(
    val name: String,
    val path: String,
    val sizeBytes: Long,
    val modifiedMs: Long,
    /** "Internal storage", or the USB drive's label. */
    val volume: String,
    /** Set for files found through MediaStore; deletion then goes through the system's confirm dialog. */
    val mediaUri: Uri?,
)

/**
 * Finds the biggest files on internal shared storage and on USB drives.
 *
 * - With "All files access" (full build): walks every mounted volume directly.
 * - Otherwise: asks MediaStore, which indexes photos, videos and music on all volumes,
 *   including USB drives. Non-media files (APKs, ZIPs) are not visible this way.
 *
 * App-private folders (Android/data, Android/obb) are off-limits to every app since Android 11.
 */
class LargeFileScanner(private val context: Context) {

    suspend fun scan(minBytes: Long = 50L * 1024 * 1024, limit: Int = 200): List<LargeFile> =
        if (SystemAccess.hasAllFilesAccess(context)) walkVolumes(minBytes, limit)
        else queryMediaStore(minBytes, limit)

    private suspend fun queryMediaStore(minBytes: Long, limit: Int): List<LargeFile> {
        val volumes: Collection<String> =
            if (Build.VERSION.SDK_INT >= 29) MediaStore.getExternalVolumeNames(context) else listOf("external")
        val out = ArrayList<LargeFile>()
        for (volume in volumes) {
            currentCoroutineContext().ensureActive()
            val base = MediaStore.Files.getContentUri(volume)
            @Suppress("DEPRECATION")
            val projection = arrayOf(
                MediaStore.MediaColumns._ID,
                MediaStore.MediaColumns.DISPLAY_NAME,
                MediaStore.MediaColumns.SIZE,
                MediaStore.MediaColumns.DATE_MODIFIED,
                MediaStore.MediaColumns.DATA,
                MediaStore.Files.FileColumns.MEDIA_TYPE,
            )
            try {
                context.contentResolver.query(
                    base, projection,
                    "${MediaStore.MediaColumns.SIZE} >= ?", arrayOf(minBytes.toString()),
                    "${MediaStore.MediaColumns.SIZE} DESC",
                )?.use { c ->
                    val label = volumeLabel(volume)
                    while (c.moveToNext() && out.size < limit * 2) {
                        val id = c.getLong(0)
                        // createDeleteRequest only accepts URIs from the typed media collections.
                        val collection = when (c.getInt(5)) {
                            MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO -> MediaStore.Video.Media.getContentUri(volume)
                            MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE -> MediaStore.Images.Media.getContentUri(volume)
                            MediaStore.Files.FileColumns.MEDIA_TYPE_AUDIO -> MediaStore.Audio.Media.getContentUri(volume)
                            else -> base
                        }
                        out += LargeFile(
                            name = c.getString(1) ?: "(unnamed)",
                            path = c.getString(4) ?: "",
                            sizeBytes = c.getLong(2),
                            modifiedMs = c.getLong(3) * 1000,
                            volume = label,
                            mediaUri = ContentUris.withAppendedId(collection, id),
                        )
                    }
                }
            } catch (_: Exception) {
                // Volume unmounted mid-scan or permission missing: skip it.
            }
        }
        return out.sortedByDescending { it.sizeBytes }.take(limit)
    }

    private suspend fun walkVolumes(minBytes: Long, limit: Int): List<LargeFile> {
        val heap = PriorityQueue<LargeFile>(compareBy { it.sizeBytes })
        for ((root, label) in volumeRoots()) {
            val skip = setOf(File(root, "Android/data").path, File(root, "Android/obb").path)
            val stack = ArrayDeque<File>().apply { add(root) }
            var visited = 0
            while (stack.isNotEmpty()) {
                if (++visited % 256 == 0) currentCoroutineContext().ensureActive()
                val dir = stack.removeLast()
                val children = dir.listFiles() ?: continue
                for (f in children) {
                    if (f.isDirectory) {
                        if (f.path !in skip && !isSymlink(f)) stack.add(f)
                    } else {
                        val len = f.length()
                        if (len >= minBytes) {
                            heap += LargeFile(f.name, f.path, len, f.lastModified(), label, null)
                            if (heap.size > limit) heap.poll()
                        }
                    }
                }
            }
        }
        return heap.sortedByDescending { it.sizeBytes }
    }

    private fun isSymlink(f: File) = runCatching { f.canonicalPath != f.absolutePath }.getOrDefault(true)

    private fun volumeRoots(): List<Pair<File, String>> {
        val sm = context.getSystemService(StorageManager::class.java)
        if (Build.VERSION.SDK_INT >= 30) {
            return sm.storageVolumes.mapNotNull { v ->
                val dir = v.directory ?: return@mapNotNull null
                dir to if (v.isPrimary) "Internal storage" else v.getDescription(context)
            }
        }
        @Suppress("DEPRECATION")
        val primary = Environment.getExternalStorageDirectory()
        val others = File("/storage").listFiles()
            ?.filter { it.isDirectory && it.canRead() && it.name != "emulated" && it.name != "self" }
            .orEmpty()
        return listOf(primary to "Internal storage") + others.map { it to "USB: ${it.name}" }
    }

    private fun volumeLabel(mediaStoreVolume: String): String {
        if (mediaStoreVolume == MediaStore.VOLUME_EXTERNAL_PRIMARY || mediaStoreVolume == "external") {
            return "Internal storage"
        }
        if (Build.VERSION.SDK_INT >= 30) {
            val sm = context.getSystemService(StorageManager::class.java)
            sm.storageVolumes.firstOrNull { it.mediaStoreVolumeName == mediaStoreVolume }
                ?.let { return it.getDescription(context) }
        }
        return "USB drive ($mediaStoreVolume)"
    }

    /** Direct delete for files found by walking (requires All files access). */
    fun deleteFile(file: LargeFile): Boolean = file.mediaUri == null && File(file.path).delete()

    /** Pre-Android 11 MediaStore delete. On 11+ use MediaStore.createDeleteRequest instead. */
    fun deleteMediaLegacy(file: LargeFile): Boolean =
        file.mediaUri != null && runCatching { context.contentResolver.delete(file.mediaUri, null, null) > 0 }
            .getOrDefault(false)
}
