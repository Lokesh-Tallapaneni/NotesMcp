package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Search hides what every list hides; an empty answer says such matches exist, in the web's words. */
@RunWith(AndroidJUnit4::class)
class SearchHiddenMatchesTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(hidden: Int) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            LazyColumn {
                searchRows(
                    SearchUiState.Results(SearchResults(emptyList(), emptyList(), false, hiddenMatches = hidden)),
                    onJump = {}
                )
            }
        }
    }

    @Test
    fun anEmptySearchSaysHowManyMatchesAreHiddenAndWhy() {
        show(3)
        rule.onNodeWithText("Nothing found.").assertExists()
        rule.onNodeWithText("3 matches are hidden: they are archived, in an archived project, or snoozed.")
            .assertExists()
    }

    @Test
    fun oneHiddenMatchIsSingular() {
        show(1)
        rule.onNodeWithText("1 match is hidden: it is archived, in an archived project, or snoozed.").assertExists()
    }

    @Test
    fun atTheServerCapTheCountSaysThereMayBeMore() {
        show(100)
        rule.onNodeWithText("100+ matches are hidden: they are archived, in an archived project, or snoozed.")
            .assertExists()
    }

    @Test
    fun nothingHiddenAddsNoLine() {
        show(0)
        rule.onNodeWithText("hidden", substring = true).assertDoesNotExist()
    }
}
