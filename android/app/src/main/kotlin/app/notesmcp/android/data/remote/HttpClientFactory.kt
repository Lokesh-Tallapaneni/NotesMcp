package app.notesmcp.android.data.remote

import java.time.Duration
import okhttp3.OkHttpClient

private val CONNECT_TIMEOUT: Duration = Duration.ofSeconds(10)
private val READ_TIMEOUT: Duration = Duration.ofSeconds(30)
private val CALL_TIMEOUT: Duration = Duration.ofSeconds(45)

/**
 * The one OkHttp client: explicit timeouts on every call, no request or response logging, and no redirects
 * (the spec forbids following one, and a redirect would carry the API key to another host).
 */
fun createHttpClient(): OkHttpClient = OkHttpClient.Builder()
    .connectTimeout(CONNECT_TIMEOUT)
    .readTimeout(READ_TIMEOUT)
    .callTimeout(CALL_TIMEOUT)
    .followRedirects(false)
    .followSslRedirects(false)
    .build()
