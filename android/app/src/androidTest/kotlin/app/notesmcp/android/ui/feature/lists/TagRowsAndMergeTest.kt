package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A tag's count says what it counts, its actions sit behind a visible ⋯, and Merge picks from the existing tags. */
@RunWith(AndroidJUnit4::class)
class TagRowsAndMergeTest {
    @get:Rule
    val rule = createComposeRule()

    private val tags = listOf(TagSummary("bills", 321), TagSummary("bill", 1), TagSummary("home", 4))

    @Test
    fun theCountSaysItemsAndTheDotsOpenTheActions() {
        val managed = mutableListOf<String>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { tagRows(tags, {}, {}) { managed += it } }
            }
        }
        rule.onNodeWithText("321 items", substring = true).assertIsDisplayed()
        rule.onNodeWithText("1 item", substring = true).assertIsDisplayed()
        rule.onNodeWithContentDescription("Actions for #bill").performClick()
        assertEquals(listOf("bill"), managed)
    }

    @Test
    fun mergePicksAnotherTagAndSaysWhatHappensFirst() {
        val merged = mutableListOf<String>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TagMergeFlow("bill", tags, {}) { merged += it } }
        }
        rule.onNodeWithText("Merge #bill into which tag?").assertIsDisplayed()
        rule.onNodeWithText("#bill · 1 item").assertDoesNotExist()
        rule.onNodeWithText("#bills · 321 items").performClick()
        val said = "The 1 item tagged #bill will be tagged #bills instead, and #bill goes."
        rule.onNodeWithText(said).assertIsDisplayed()
        rule.onNodeWithText("Merge").performClick()
        assertEquals(listOf("bills"), merged)
    }
}
