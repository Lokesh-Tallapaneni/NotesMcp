package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.format.Mentions
import app.notesmcp.android.domain.model.Person
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Picking an `@` suggestion replaces the text; typing on must land after the mention, not inside it. */
@RunWith(AndroidJUnit4::class)
class MentionCursorTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun typingAfterAPickedMentionLandsAfterIt() {
        var text by mutableStateOf("")
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Column { AppTextField(text, { text = it }, label = "Notes", singleLine = false) }
            }
        }
        val field = rule.onNodeWithContentDescription("Notes")
        field.performClick()
        field.performTextInput("Ask @Mi")
        rule.runOnIdle {
            val trigger = requireNotNull(Mentions.trailing(text))
            text = Mentions.insert(text, trigger, Person(id = "Mira", name = "Mira", detail = null))
        }
        field.performTextInput("x")
        rule.runOnIdle { assertEquals("Ask @[Mira](person:Mira) x", text) }
    }
}
