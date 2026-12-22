package app.notesmcp.android.ui

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Screens read "now" from LocalAppClock or a clock they are given, never the wall clock, so a fake clock drives them
 * in tests and a swipe, a toast and a sheet agree on what today is (MOB-218).
 */
class NoWallClockTest {
    private val ui = File("src/main/kotlin/app/notesmcp/android/ui")
    private val wallClock =
        Regex("""\b(Instant|LocalDate|LocalDateTime|ZonedDateTime|OffsetDateTime)\.now\(|currentTimeMillis""")

    /** Defaults of parameters every caller passes; only previews and tests fall back to them. */
    private val defaults = listOf(
        "clock: () -> ClockContext = { ClockContext(Instant.now(), ZoneOffset.UTC) },",
        "val today: LocalDate = LocalDate.now(zone ?: ZoneId.systemDefault())"
    )

    @Test
    fun `no screen reads the wall clock`() {
        val found = ui.walkTopDown()
            .filter { it.extension == "kt" }
            .flatMap { file ->
                file.readLines().withIndex()
                    .filter { (_, line) -> wallClock.containsMatchIn(line) && line.trim() !in defaults }
                    .map { (i, line) -> "${file.name}:${i + 1}: ${line.trim()}" }
            }.toList()
        assertEquals(emptyList<String>(), found)
    }
}
