package app.notesmcp.android.data.repository

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.FileApi
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.domain.model.ItemAttachment
import java.io.File
import java.security.MessageDigest
import java.util.UUID

/**
 * Attachment files kept in the app's cache folder ([root], wiped on sign-out). A file is downloaded once with the
 * key in the request header, written under a sanitised name, and read from the cache afterwards and while offline.
 */
class AttachmentFiles(private val api: FileApi, private val connectivity: ConnectivityMonitor, private val root: File) {
    /** Where [attachment] lives in the cache, downloaded or not. */
    fun fileFor(attachment: ItemAttachment): File =
        File(File(root, AttachmentKinds.safeFileName(attachment.id)), AttachmentKinds.safeFileName(attachment.name))

    /** The cached copy, if a complete one is there. */
    fun cached(attachment: ItemAttachment): File? = fileFor(attachment).takeIf { it.isFile && it.length() > 0 }

    /** The cached copy, else a download; offline with nothing cached is [AppError.Offline]. */
    suspend fun get(attachment: ItemAttachment, onProgress: (Long, Long?) -> Unit): AppResult<File> {
        cached(attachment)?.let { return AppResult.Success(it) }
        if (!connectivity.isOnline) return AppResult.Failure(AppError.Offline)
        if (attachment.sizeBytes > AttachmentKinds.MAX_BYTES) {
            return AppResult.Failure(AppError.TooLarge(AttachmentKinds.MAX_BYTES))
        }
        val target = fileFor(attachment)
        val part = partFor(target)
        return when (val result = api.downloadAttachment(attachment.id, part, AttachmentKinds.MAX_BYTES, onProgress)) {
            is AppResult.Failure -> result
            is AppResult.Success -> keep(part, target, "file")
        }
    }

    /** A picture shown inside a note: `attachment:<id>` or a web address (fetched by the server), cached by name. */
    suspend fun noteImage(url: String): AppResult<File> {
        val target = File(File(root, NOTE_IMAGES), digestOf(url))
        if (target.isFile && target.length() > 0) return AppResult.Success(target)
        if (!connectivity.isOnline) return AppResult.Failure(AppError.Offline)
        target.parentFile?.mkdirs()
        val part = partFor(target)
        val attachment = ATTACHMENT_REF.matchEntire(url)?.groupValues?.get(1)
        val result = if (attachment != null) {
            api.downloadAttachmentImage(attachment, part, AttachmentKinds.MAX_BYTES)
        } else {
            api.downloadRemoteImage(url, part, AttachmentKinds.MAX_BYTES)
        }
        return when (result) {
            is AppResult.Failure -> result
            is AppResult.Success -> keep(part, target, "image")
        }
    }

    /** A download's own temporary file, so two loads of one target never write the same path. */
    private fun partFor(target: File) = File(target.parentFile, "${target.name}.${UUID.randomUUID()}$PART_SUFFIX")

    /** Moves a finished download into place; if another load of the same target already did, that copy stands. */
    private fun keep(part: File, target: File, what: String): AppResult<File> = when {
        part.renameTo(target) -> AppResult.Success(target)
        target.isFile && target.length() > 0 -> {
            part.delete()
            AppResult.Success(target)
        }
        else -> AppResult.Failure(AppError.BadResponse("could not keep the $what"))
    }

    /** Removes every cached file (sign-out). */
    fun clear() {
        root.deleteRecursively()
    }

    private companion object {
        const val PART_SUFFIX = ".part"
        const val NOTE_IMAGES = "note-images"

        fun digestOf(url: String): String =
            MessageDigest.getInstance("SHA-256").digest(url.toByteArray()).joinToString("") { "%02x".format(it) }

        val ATTACHMENT_REF = Regex("^attachment:([A-Za-z0-9]{8,40})$")
    }
}
