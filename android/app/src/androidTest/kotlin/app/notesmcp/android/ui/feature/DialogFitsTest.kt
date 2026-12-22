package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A form taller than the screen (many agents, a large font) scrolls, and its buttons stay reachable. */
@RunWith(AndroidJUnit4::class)
class DialogFitsTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun aDialogTallerThanTheScreenKeepsItsButtonsInView() {
        var saved = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AppDialog("New group", onDismiss = {}, actions = {
                    AppButton("Make group", { saved++ }, style = ButtonStyle.PRIMARY)
                }) {
                    repeat(ROWS) { AppText("Agent $it") }
                }
            }
        }
        rule.onNodeWithText("Make group").assertIsDisplayed().performClick()
        assertEquals(1, saved)
        rule.onNodeWithText("Agent ${ROWS - 1}").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Make group").assertIsDisplayed()
    }

    private companion object {
        const val ROWS = 60
    }
}
