package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.common.LocalSearchFor
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.notes.notesContent
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A filter reads only the loaded notes: with more on the server it says so and offers the full search. */
@RunWith(AndroidJUnit4::class)
class NotesFilterScopeTest {
    @get:Rule
    val rule = createComposeRule()

    private val searched = mutableListOf<String>()

    private val loaded = listOf(
        NoteSummary("n1", "Trip plan", "", "2026-11-20T09:00:00Z", "local", false, false, false),
        NoteSummary("n2", "Budget", "", "2026-11-19T09:00:00Z", "local", false, false, false)
    )

    private fun notes(filter: String, more: Int) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalSearchFor provides { searched += it }) {
                LazyColumn { notesContent(loaded, LocalDate.of(2026, 11, 20), filter, {}, {}, more = more) }
            }
        }
    }

    @Test
    fun aFilterWithNoLoadedMatchSaysWhatItSearchedAndOffersEveryNote() {
        notes(filter = "invoice", more = 300)
        rule.onNodeWithText("No notes match.").assertExists()
        rule.onNodeWithText("Searched the 2 loaded notes.").assertExists()
        rule.onNodeWithText("Search all notes").performClick()
        assertEquals(listOf("invoice"), searched)
    }

    @Test
    fun aFilterThatMatchesStillSaysOnlyTheLoadedNotesWereRead() {
        notes(filter = "trip", more = 300)
        rule.onNodeWithText("Trip plan").assertExists()
        rule.onNodeWithText("Searched the 2 loaded notes.").assertExists()
    }

    @Test
    fun withEveryNoteLoadedTheFilterIsTheWholeAnswer() {
        notes(filter = "invoice", more = 0)
        rule.onNodeWithText("No notes match.").assertExists()
        rule.onNodeWithText("Search all notes").assertDoesNotExist()
    }

    @Test
    fun noFilterNoNotice() {
        notes(filter = "", more = 300)
        rule.onNodeWithText("Search all notes").assertDoesNotExist()
    }
}
