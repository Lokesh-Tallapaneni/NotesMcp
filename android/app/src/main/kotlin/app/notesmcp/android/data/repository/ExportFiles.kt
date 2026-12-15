package app.notesmcp.android.data.repository

import java.io.File
import java.util.UUID

/**
 * Where a shared export is written: a folder of its own under the exports folder, so a later export with the same
 * name never overwrites a file that an earlier share's read grant still opens. Exports older than [KEEP_MS] are
 * cleared first; by then the app they were shared with has read them.
 */
internal object ExportFiles {
    const val KEEP_MS = 24L * 60 * 60 * 1000

    fun fresh(folder: File, name: String, nowMs: Long): File {
        folder.listFiles()?.filter { nowMs - it.lastModified() > KEEP_MS }?.forEach { it.deleteRecursively() }
        val own = File(folder, UUID.randomUUID().toString())
        own.mkdirs()
        return File(own, name)
    }
}
