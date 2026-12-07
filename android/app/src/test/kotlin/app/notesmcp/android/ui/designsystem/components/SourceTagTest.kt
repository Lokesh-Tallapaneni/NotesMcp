package app.notesmcp.android.ui.designsystem.components

import app.notesmcp.android.data.mapper.toSummary
import app.notesmcp.android.data.remote.dto.SourceDto
import org.junit.Assert.assertEquals
import org.junit.Test

class SourceTagTest {
    private val sources = listOf(
        SourceDto(name = "github", title = "GitHub", shortCode = "GH"),
        // A provider added on the server after this app was built.
        SourceDto(name = "acme", title = "Acme Tracker", shortCode = "AC")
    ).map { it.toSummary() }.associate { it.name to SourceLabel(it.title, it.shortCode) }

    @Test
    fun `a source is named and coded as the server's registry says`() {
        assertEquals("Acme Tracker", sourceName("acme", sources))
        assertEquals("AC", sourceCode("acme", sources))
        assertEquals("GH", sourceCode("github", sources))
    }

    @Test
    fun `a source the server did not list stands for itself`() {
        assertEquals("linear", sourceName("linear", sources))
        assertEquals("LI", sourceCode("linear", sources))
    }

    @Test
    fun `an older server without titles falls back to the name`() {
        val summary = SourceDto(name = "todoist").toSummary()
        assertEquals("todoist", summary.title)
        assertEquals("TO", summary.shortCode)
    }
}
