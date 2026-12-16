package app.notesmcp.android.ui.navigation

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.LocalOpenItem
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class TwoPaneLayoutTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(open: String?) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            TwoPaneLayout(
                R.string.two_pane_pick_task,
                open,
                list = TwoPaneSlot("list") { AppText("list open=${LocalOpenItem.current}") },
                detail = open?.let { TwoPaneSlot(it) { AppText("detail") } }
            )
        }
    }

    @Test
    fun withNothingOpenTheDetailPaneSaysWhatToDo() {
        show(null)
        rule.onNodeWithTag("pane-list").assertIsDisplayed()
        rule.onNodeWithText("Select a task to see it here.").assertIsDisplayed()
    }

    @Test
    fun anOpenItemShowsBesideTheListWhichKnowsWhichRowToMark() {
        show("i1")
        rule.onNodeWithText("detail").assertIsDisplayed()
        rule.onNodeWithText("list open=i1").assertIsDisplayed()
    }
}
