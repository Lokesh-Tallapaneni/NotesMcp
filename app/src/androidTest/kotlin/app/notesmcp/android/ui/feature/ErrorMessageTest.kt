package app.notesmcp.android.ui.feature

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ErrorMessageTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(error: AppError) =
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { AppText(error.message()) } }

    @Test
    fun aRefusalWithNoTextIsReplacedByPlainWords() {
        show(AppError.Refused("", ""))
        rule.onNodeWithText("The server refused this request. Check that your key is allowed to do it.").assertExists()
    }

    @Test
    fun aValidationWithNoReasonIsReplacedByPlainWords() {
        show(AppError.Validation(null, ""))
        rule.onNodeWithText("The server could not accept that. Check what you entered and try again.").assertExists()
    }

    @Test
    fun theServersOwnWordsAreShownWhenItGaveSome() {
        show(AppError.Refused("nope", "This address is not allowed"))
        rule.onNodeWithText("This address is not allowed").assertExists()
    }
}
