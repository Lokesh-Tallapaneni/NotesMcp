package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** "6 items created" opens in place to every item it covers, each of which opens, and folds again. */
@RunWith(AndroidJUnit4::class)
class GroupedChangeOpensTest {
    @get:Rule
    val rule = createComposeRule()

    private fun created(n: Int) = ChangeEntry(
        n.toLong(), "item-$n", "Item $n", "local", "add_item", "agent", "2026-12-16T10:00:00+00:00",
        emptyList(), true, null, false, null
    )

    @Test
    fun theGroupListsEveryItemAndEachOneOpens() {
        val opened = mutableListOf<String>()
        val group = ChangeLine.Repeated((1..6).map(::created))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { LazyColumn { activityRows(listOf(group)) { opened += it } } }
        }
        rule.onNodeWithText("Item 6").assertDoesNotExist()
        rule.onNodeWithText("6 items created", substring = true).performClick()
        rule.onNodeWithText("Item 6").assertIsDisplayed()
        rule.onNodeWithText("Item 6").performClick()
        assertEquals(listOf("item-6"), opened)
        rule.onNodeWithText("Show fewer").performClick()
        rule.onNodeWithText("Item 6").assertDoesNotExist()
    }
}
