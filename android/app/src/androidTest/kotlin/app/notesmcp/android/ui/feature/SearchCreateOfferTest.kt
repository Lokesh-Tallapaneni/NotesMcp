package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.search.CreateOffer
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A search that finds nothing offers to create the typed words as a task, as the web's palette and search do. */
@RunWith(AndroidJUnit4::class)
class SearchCreateOfferTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun anEmptySearchOffersToCreateWhatWasTyped() {
        var created = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn {
                    searchRows(
                        SearchUiState.Results(SearchResults(emptyList(), emptyList(), false)),
                        onJump = {},
                        create = CreateOffer("Call Sam fri") { created++ }
                    )
                }
            }
        }
        rule.onNodeWithText("No matches").assertExists()
        rule.onNodeWithText("Results").assertDoesNotExist()
        rule.onNodeWithText("Create task “Call Sam fri”").performClick()
        assertEquals(1, created)
    }
}
