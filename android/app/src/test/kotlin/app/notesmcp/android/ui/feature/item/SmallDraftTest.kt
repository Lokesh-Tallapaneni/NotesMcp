package app.notesmcp.android.ui.feature.item

import androidx.compose.runtime.saveable.SaverScope
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** A long note's draft never goes into the saved-state Bundle, which crashes the app on stop past about 1 MB. */
class SmallDraftTest {
    private val scope = SaverScope { true }

    private fun saved(text: String?): String? = with(SmallDraft) { scope.save(text) }

    @Test
    fun `a draft up to the limit is saved`() {
        val text = "a".repeat(SAVED_DRAFT_MAX_CHARS)
        assertEquals(text, saved(text))
    }

    @Test
    fun `a longer draft is not saved, and nothing is saved before an edit`() {
        assertNull(saved("a".repeat(SAVED_DRAFT_MAX_CHARS + 1)))
        assertNull(saved(null))
    }
}
