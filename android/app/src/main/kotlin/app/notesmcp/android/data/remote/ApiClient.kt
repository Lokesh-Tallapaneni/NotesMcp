package app.notesmcp.android.data.remote

import app.notesmcp.android.core.connectivity.API_REVISION_HEADER
import app.notesmcp.android.core.connectivity.ApiRevisionWatch
import app.notesmcp.android.core.connectivity.RequestObserver
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.core.time.SystemAppClock
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response

private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
private const val DOWNLOAD_BUFFER = 64 * 1024

/** Where the server is and which key to send. Read on every call so a new connection takes effect at once. */
interface Connection {
    fun baseUrl(): String?

    fun apiKey(): String?
}

/**
 * The one HTTP client. Adds the bearer key, decodes JSON with the given strategy, and returns an
 * [AppResult]; callers never see OkHttp, status codes or exceptions.
 */
class ApiClient(
    private val http: OkHttpClient,
    private val connection: Connection,
    private val dispatchers: AppDispatchers,
    private val gate: RateGate = RateGate(SystemAppClock),
    private val observer: RequestObserver = RequestObserver.None,
    private val json: Json = defaultJson,
    private val serverTime: ServerTimeClock? = null,
    private val apiRevision: ApiRevisionWatch? = null
) {
    suspend fun <T> get(
        path: String,
        query: Map<String, String> = emptyMap(),
        strategy: DeserializationStrategy<T>,
        authenticated: Boolean = true
    ): AppResult<T> = execute(strategy, exemptFromLimit = !authenticated) { base ->
        Request.Builder().url(url(base, path, query)).get().auth(authenticated).build()
    }

    suspend fun <T> post(
        path: String,
        bodyJson: String = "{}",
        query: Map<String, String> = emptyMap(),
        strategy: DeserializationStrategy<T>,
        authenticated: Boolean = true
    ): AppResult<T> = execute(strategy, exemptFromLimit = !authenticated) { base ->
        val body = bodyJson.toRequestBody(JSON_MEDIA)
        Request.Builder().url(url(base, path, query)).post(body).auth(authenticated).build()
    }

    suspend fun <T> patch(
        path: String,
        bodyJson: String,
        strategy: DeserializationStrategy<T>
    ): AppResult<T> = execute(strategy) { base ->
        Request.Builder().url(url(base, path, emptyMap())).patch(bodyJson.toRequestBody(JSON_MEDIA)).auth(true).build()
    }

    suspend fun <T> put(
        path: String,
        bodyJson: String,
        strategy: DeserializationStrategy<T>
    ): AppResult<T> = execute(strategy) { base ->
        Request.Builder().url(url(base, path, emptyMap())).put(bodyJson.toRequestBody(JSON_MEDIA)).auth(true).build()
    }

    /** [query] is a list of pairs so a name can repeat (`ids=a&ids=b`). */
    suspend fun <T> delete(
        path: String,
        query: List<Pair<String, String>> = emptyList(),
        strategy: DeserializationStrategy<T>
    ): AppResult<T> =
        execute(strategy) { base -> Request.Builder().url(url(base, path, query)).delete().auth(true).build() }

    /**
     * Streams [path] into [target] with the key in the header (never in the URL), reporting bytes so far and the
     * total when known. More than [maxBytes] is refused as [AppError.TooLarge]; a partial file is always removed.
     */
    suspend fun download(
        path: String,
        target: File,
        maxBytes: Long,
        onProgress: (read: Long, total: Long?) -> Unit,
        query: Map<String, String> = emptyMap()
    ): AppResult<Unit> = withContext(dispatchers.io) {
        val base = connection.baseUrl()?.toHttpUrlOrNull()
            ?: return@withContext AppResult.Failure(AppError.BadResponse("no server address"))
        val waiting = gate.remainingSeconds()
        if (waiting > 0) return@withContext AppResult.Failure(AppError.RateLimited(waiting))
        val request = Request.Builder().url(url(base, path, query)).get().auth(true).build()
        val result = try {
            http.newCall(request).await().use { response -> save(response, target, maxBytes, onProgress) }
        } catch (e: IOException) {
            AppResult.Failure(ErrorMapper.fromException(e))
        }
        if (result is AppResult.Failure) target.delete()
        observe(result, exemptFromLimit = false)
        result
    }

    private fun save(
        response: Response,
        target: File,
        maxBytes: Long,
        onProgress: (Long, Long?) -> Unit
    ): AppResult<Unit> {
        if (!response.isSuccessful) {
            val text = response.body?.string().orEmpty()
            return AppResult.Failure(ErrorMapper.fromResponse(response.code, text, response.header("Retry-After")))
        }
        val body = response.body ?: return AppResult.Failure(AppError.BadResponse("empty file"))
        val total = body.contentLength().takeIf { it >= 0 }
        val fits = (total == null || total <= maxBytes) &&
            body.byteStream().use { copyLimited(it, target, maxBytes) { read -> onProgress(read, total) } }
        return if (fits) AppResult.Success(Unit) else AppResult.Failure(AppError.TooLarge(maxBytes))
    }

    /** Copies at most [maxBytes] into [target]; false (and a partial file) when the stream is longer. */
    private fun copyLimited(input: InputStream, target: File, maxBytes: Long, onRead: (Long) -> Unit): Boolean {
        target.parentFile?.mkdirs()
        return target.outputStream().use { output -> pump(input, output, maxBytes, onRead) }
    }

    private fun pump(input: InputStream, output: OutputStream, maxBytes: Long, onRead: (Long) -> Unit): Boolean {
        val buffer = ByteArray(DOWNLOAD_BUFFER)
        var read = 0L
        var count = input.read(buffer)
        while (count >= 0) {
            read += count
            if (read > maxBytes) return false
            output.write(buffer, 0, count)
            onRead(read)
            count = input.read(buffer)
        }
        return true
    }

    private fun Request.Builder.auth(authenticated: Boolean): Request.Builder {
        val key = connection.apiKey()
        if (authenticated && key != null) header("Authorization", "Bearer $key")
        return this
    }

    private fun url(base: HttpUrl, path: String, query: Map<String, String>): HttpUrl =
        url(base, path, query.toList())

    private fun url(base: HttpUrl, path: String, query: List<Pair<String, String>>): HttpUrl {
        val builder = base.newBuilder().addPathSegments(path.trimStart('/'))
        query.forEach { (name, value) -> builder.addQueryParameter(name, value) }
        return builder.build()
    }

    private suspend fun <T> execute(
        strategy: DeserializationStrategy<T>,
        exemptFromLimit: Boolean = false,
        build: (HttpUrl) -> Request
    ): AppResult<T> = withContext(dispatchers.io) {
        val base = connection.baseUrl()?.toHttpUrlOrNull()
            ?: return@withContext AppResult.Failure(AppError.BadResponse("no server address"))
        val waiting = if (exemptFromLimit) 0L else gate.remainingSeconds()
        if (waiting > 0) return@withContext AppResult.Failure(AppError.RateLimited(waiting))
        val result = try {
            http.newCall(build(base)).await().use { response ->
                response.headers.getDate("Date")?.let { serverTime?.heard(it.toInstant()) }
                apiRevision?.heard(response.header(API_REVISION_HEADER))
                decode(response, strategy)
            }
        } catch (e: IOException) {
            AppResult.Failure(ErrorMapper.fromException(e))
        }
        observe(result, exemptFromLimit)
        result
    }

    private fun observe(result: AppResult<*>, exemptFromLimit: Boolean) {
        when (val error = (result as? AppResult.Failure)?.error) {
            null -> observer.onAnswered()
            AppError.Offline -> observer.onUnreachable()
            AppError.ServerNotAnswering -> observer.onNoAnswer()
            is AppError.ServerTrouble -> observer.onServerTrouble()
            is AppError.RateLimited -> {
                if (!exemptFromLimit) gate.pause(error.retryAfterSeconds)
                observer.onAnswered()
            }
            else -> observer.onAnswered()
        }
    }

    private fun <T> decode(response: Response, strategy: DeserializationStrategy<T>): AppResult<T> {
        val body = response.body?.string().orEmpty()
        if (!response.isSuccessful) {
            return AppResult.Failure(ErrorMapper.fromResponse(response.code, body, response.header("Retry-After")))
        }
        // A delete answers 204 with no body: it reads as JSON null, so only a nullable strategy accepts it.
        val text = if (response.code == HTTP_NO_CONTENT) "null" else body
        return try {
            AppResult.Success(json.decodeFromString(strategy, text))
        } catch (e: SerializationException) {
            AppResult.Failure(ErrorMapper.fromException(e))
        }
    }

    companion object {
        private const val HTTP_NO_CONTENT = 204
        val defaultJson = Json {
            ignoreUnknownKeys = true
            explicitNulls = false
            // A null where the app has a default (a purged item's title) uses the default, not a crash.
            coerceInputValues = true
        }
    }
}

private suspend fun Call.await(): Response = suspendCancellableCoroutine { continuation ->
    enqueue(
        object : Callback {
            override fun onResponse(call: Call, response: Response) = continuation.resume(response)

            override fun onFailure(call: Call, e: IOException) = continuation.resumeWithException(e)
        }
    )
    continuation.invokeOnCancellation { cancel() }
}
