package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChangeEntry
import org.junit.Assert.assertEquals
import org.junit.Test

class ReviewRunsTest {
    private fun change(id: Long, actor: String, at: String) =
        ChangeEntry(id, "i$id", "Item $id", "local", "set_due", actor, at, emptyList(), true, null, false, null)

    @Test
    fun `one actor's changes within two minutes are one run, as on the web`() {
        val runs = ReviewRuns.group(
            listOf(
                change(5, "claude", "2026-11-23T10:05:00+00:00"),
                change(4, "claude", "2026-11-23T10:04:00+00:00"),
                change(3, "claude", "2026-11-23T10:02:30+00:00"),
                // More than two minutes before the run's oldest change: a new run.
                change(2, "claude", "2026-11-23T09:59:00+00:00"),
                change(1, "codex", "2026-11-23T09:58:30+00:00")
            )
        )
        assertEquals(listOf(listOf(5L, 4L, 3L), listOf(2L), listOf(1L)), runs.map { run -> run.map { it.id } })
    }
}
