package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import java.io.File

/** File transfers that are not JSON: an attachment's bytes, streamed to disk. */
class FileApi(private val client: ApiClient) {
    /** The attachment's bytes into [target], at most [maxBytes]; see [ApiClient.download]. */
    suspend fun downloadAttachment(
        id: String,
        target: File,
        maxBytes: Long,
        onProgress: (Long, Long?) -> Unit
    ): AppResult<Unit> = client.download("api/v1/attachments/$id/file", target, maxBytes, onProgress)

    /** A picture a note links to on the web, fetched by the server (never by the phone) into [target]. */
    suspend fun downloadRemoteImage(url: String, target: File, maxBytes: Long): AppResult<Unit> =
        client.download("api/v1/media", target, maxBytes, { _, _ -> }, mapOf("url" to url))

    /** An attachment named in a note as `attachment:<id>`, into [target]. */
    suspend fun downloadAttachmentImage(id: String, target: File, maxBytes: Long): AppResult<Unit> =
        downloadAttachment(id, target, maxBytes) { _, _ -> }
}
