package app.notesmcp.android.ui.common

import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import kotlin.math.abs
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A dialog's Cancel and Save sit on the right, Save last, as in every other dialog and form. */
@RunWith(AndroidJUnit4::class)
class CommentDialogButtonsTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun cancelAndSaveSitOnTheRightWithSaveLast() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { CommentDialog(null, {}, {}, initial = "Looks good") }
        }
        val field = rule.onNodeWithText("Looks good").getBoundsInRoot()
        val cancel = rule.onNodeWithText("Cancel").getBoundsInRoot()
        val save = rule.onNodeWithText("Save").getBoundsInRoot()
        // The row and the field fill the same width, so right-aligned buttons end where the field ends,
        // on a narrow dialog too.
        assertTrue("Save ends at the right edge", abs((save.right - field.right).value) <= 1f)
        assertTrue("Save comes last", save.left > cancel.right)
    }
}
