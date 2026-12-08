package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.RecordHit
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Records past the first page can be reached on the phone, as with the web's "Show more records". */
@RunWith(AndroidJUnit4::class)
class SearchRecordPagingTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun moreMatchingRecordsAreOneTapAway() {
        var asked = 0
        val hit = RecordHit("r1", "Backend Engineer", "Job", "p1", "Job hunt")
        val results = SearchResults(
            emptyList(),
            emptyList(),
            false,
            listOf(hit),
            recordsTotal = 3,
            recordsCursor = "c1"
        )
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { searchRows(SearchUiState.Results(results), onJump = {}, onMoreRecords = { asked++ }) }
            }
        }
        rule.onNodeWithText("1 of 3 shown").assertExists()
        rule.onNodeWithText("Load more (2 left)").performClick()
        assertEquals(1, asked)
    }
}
