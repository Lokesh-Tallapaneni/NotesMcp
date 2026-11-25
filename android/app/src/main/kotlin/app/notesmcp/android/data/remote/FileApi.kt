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
}
