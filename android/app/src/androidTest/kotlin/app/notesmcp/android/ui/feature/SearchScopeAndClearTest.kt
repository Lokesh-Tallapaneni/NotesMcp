package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.search.SearchScope
import app.notesmcp.android.ui.feature.search.SearchScreen
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Search lists each task once, can be narrowed to tasks, notes or records, and clears with one tap. */
@RunWith(AndroidJUnit4::class)
class SearchScopeAndClearTest {
    @get:Rule
    val rule = createComposeRule()

    private val task = NoteSummary("t1", "Pay the api bill", "", "2026-11-20T09:00:00Z", "local", true, false, false)
    private val note = NoteSummary("n1", "Api design notes", "", "2026-11-20T09:00:00Z", "local", false, false, false)
    private val results = SearchResults(
        items = listOf(task, note),
        jump = listOf(
            PaletteEntry("item", "t1", "Pay the api bill", "local", "/item/t1"),
            PaletteEntry("project", "p1", "API", "", "/projects/p1")
        ),
        fromSavedData = false
    )

    private fun show() = rule.setContent {
        var scope by remember { mutableStateOf(SearchScope.ALL) }
        AppTheme(dark = false, reduceMotion = true) {
            LazyColumn { searchRows(SearchUiState.Results(results), {}, scope = scope, onScope = { scope = it }) }
        }
    }

    @Test
    fun jumpToKeepsPlacesAndEachTaskShowsOnceUnderResults() {
        show()
        rule.onNodeWithText("API").assertIsDisplayed()
        assertEquals(1, rule.onAllNodesWithText("Pay the api bill").fetchSemanticsNodes().size)
    }

    @Test
    fun theTasksScopeShowsOnlyTasks() {
        show()
        rule.onNodeWithText("Tasks", substring = true).performClick()
        rule.onNodeWithText("Pay the api bill").assertIsDisplayed()
        rule.onNodeWithText("Api design notes").assertDoesNotExist()
        rule.onNodeWithText("API").assertDoesNotExist()
    }

    @Test
    fun theClearButtonEmptiesTheBox() {
        val typed = mutableListOf<String>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { SearchScreen("api", SearchUiState.Idle, { typed += it }, {}) }
        }
        rule.onNodeWithContentDescription("Clear search").performClick()
        assertEquals(listOf(""), typed)
    }

    @Test
    fun anEmptyBoxHasNoClearButton() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { SearchScreen("", SearchUiState.Idle, {}, {}) }
        }
        rule.onNodeWithContentDescription("Clear search").assertDoesNotExist()
    }
}
