package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A search that finds nothing offers the server's close spelling, in the web's words; a tap searches it. */
@RunWith(AndroidJUnit4::class)
class SearchDidYouMeanTest {
    @get:Rule
    val rule = createComposeRule()

    private var asked: String? = null

    private fun show(suggestion: String?, count: Int) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            LazyColumn {
                searchRows(
                    SearchUiState.Results(
                        SearchResults(
                            emptyList(),
                            emptyList(),
                            false,
                            didYouMean = suggestion,
                            didYouMeanCount = count
                        )
                    ),
                    onJump = {},
                    onSuggest = { asked = it }
                )
            }
        }
    }

    @Test
    fun anEmptySearchOffersTheCloseSpellingAndATapSearchesIt() {
        show("osprey", 2)
        rule.onNodeWithText("Nothing found.").assertExists()
        rule.onNodeWithText("Did you mean osprey? 2 results.").performClick()
        assertEquals("osprey", asked)
    }

    @Test
    fun oneResultIsSingular() {
        show("osprey", 1)
        rule.onNodeWithText("Did you mean osprey? 1 result.").assertExists()
    }

    @Test
    fun noSuggestionAddsNoLine() {
        show(null, 0)
        rule.onNodeWithText("Did you mean", substring = true).assertDoesNotExist()
    }
}
