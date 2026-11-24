package app.notesmcp.android.data.outbox

import java.time.Duration

/** How long a sent-once create can still be resent without the user checking first. */
object OutboxWindow {
    /** Without the server's word that it remembers keys, a resend could duplicate, so the window is short. */
    val UNKNOWN_SERVER: Duration = Duration.ofHours(20)

    private const val MARGIN_DAYS = 1L

    /** A server that remembers a create's key for [idempotencyDays] makes a resend inside that time harmless. */
    fun staleAfter(idempotencyDays: Int?): Duration {
        if (idempotencyDays == null || idempotencyDays <= MARGIN_DAYS) return UNKNOWN_SERVER
        return Duration.ofDays(idempotencyDays - MARGIN_DAYS)
    }
}
