package app.notesmcp.android.data.remote

import app.notesmcp.android.core.time.AppClock
import java.time.Instant

private const val MILLIS_PER_SECOND = 1000L

/** After a 429 the client sends nothing until the server's Retry-After has passed (spec 6). */
class RateGate(private val clock: AppClock) {
    @Volatile
    private var pausedUntil: Instant = Instant.EPOCH

    fun remainingSeconds(): Long {
        val millis = pausedUntil.toEpochMilli() - clock.now().toEpochMilli()
        return if (millis <= 0) 0 else (millis + MILLIS_PER_SECOND - 1) / MILLIS_PER_SECOND
    }

    fun pause(seconds: Long) {
        pausedUntil = clock.now().plusSeconds(seconds)
    }
}
