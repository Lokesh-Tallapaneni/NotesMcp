package app.notesmcp.android.domain.format

import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

class ChatExportNameTest {
    private val day = LocalDate.parse("2026-12-15")

    @Test
    fun `a title becomes a lower-case slug with the day`() {
        assertEquals("chat-launch-plan-2026-12-15.md", chatExportName("Launch: Plan!", day))
    }

    @Test
    fun `a title with no plain letters is called chat`() {
        assertEquals("chat-chat-2026-12-15.md", chatExportName("Привет", day))
    }
}
