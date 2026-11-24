package app.notesmcp.android.core.time

import java.time.Instant

/**
 * The server's time, as far as the phone knows it: the phone's clock moved by the difference seen in the `Date`
 * header of the last answer. Until an answer has arrived it is the phone's own clock. Second resolution only.
 */
class ServerTimeClock(private val phone: AppClock) : AppClock {
    @Volatile
    private var offsetMs: Long? = null

    override fun now(): Instant = phone.now().plusMillis(offsetMs ?: 0L)

    /** Records the server's [serverNow] from an answer that has just arrived. */
    fun heard(serverNow: Instant) {
        offsetMs = serverNow.toEpochMilli() - phone.now().toEpochMilli()
    }
}
