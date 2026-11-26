package app.notesmcp.android.ui.navigation

import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.ui.designsystem.components.showsSourceTag
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SourceCountTest {
    private fun source(name: String, unconfigured: Boolean = false) =
        SourceSummary(name, "", name != "local", 0, "green", null, unconfigured, null)

    @Test
    fun `only sources that are set up are counted`() {
        val list = listOf(source("local"), source("github", unconfigured = true))
        assertEquals(1, enabledSourceCount(list))
        assertEquals(2, enabledSourceCount(list + source("todoist")))
    }

    @Test
    fun `before the list is read nothing is counted`() {
        assertEquals(0, enabledSourceCount(null))
    }

    @Test
    fun `a source tag shows only with two or more sources`() {
        assertFalse(showsSourceTag(0))
        assertFalse(showsSourceTag(1))
        assertTrue(showsSourceTag(2))
    }
}
