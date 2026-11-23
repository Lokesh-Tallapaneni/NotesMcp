package app.notesmcp.android.data.remote

import app.notesmcp.android.core.connectivity.RequestObserver
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.core.time.SystemAppClock
import java.io.IOException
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
    private val serverTime: ServerTimeClock? = null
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
        strategy: DeserializationStrategy<T>
    ): AppResult<T> = execute(strategy) { base ->
        Request.Builder().url(url(base, path, query)).post(bodyJson.toRequestBody(JSON_MEDIA)).auth(true).build()
    }

    suspend fun <T> patch(
        path: String,
        bodyJson: String,
        strategy: DeserializationStrategy<T>
    ): AppResult<T> = execute(strategy) { base ->
        Request.Builder().url(url(base, path, emptyMap())).patch(bodyJson.toRequestBody(JSON_MEDIA)).auth(true).build()
    }

    suspend fun <T> delete(path: String, strategy: DeserializationStrategy<T>): AppResult<T> =
        execute(strategy) { base -> Request.Builder().url(url(base, path, emptyMap())).delete().auth(true).build() }

    private fun Request.Builder.auth(authenticated: Boolean): Request.Builder {
        val key = connection.apiKey()
        if (authenticated && key != null) header("Authorization", "Bearer $key")
        return this
    }

    private fun url(base: HttpUrl, path: String, query: Map<String, String>): HttpUrl {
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
        return try {
            AppResult.Success(json.decodeFromString(strategy, body))
        } catch (e: SerializationException) {
            AppResult.Failure(ErrorMapper.fromException(e))
        }
    }

    companion object {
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
