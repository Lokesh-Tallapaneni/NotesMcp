package app.notesmcp.android.core.time

import java.time.Instant
import java.util.UUID

/** The current time, injected so tests can pin it. */
fun interface AppClock {
    fun now(): Instant
}

object SystemAppClock : AppClock {
    override fun now(): Instant = Instant.now()
}

/** Source of new unique ids (idempotency keys, local item ids), injected for deterministic tests. */
fun interface IdGenerator {
    fun newId(): String
}

object UuidIdGenerator : IdGenerator {
    override fun newId(): String = UUID.randomUUID().toString()
}
