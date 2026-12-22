package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Column
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.quickadd.QuickAddParser
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.quickadd.QuickAddContent
import app.notesmcp.android.ui.feature.quickadd.QuickAddEvent
import app.notesmcp.android.ui.feature.quickadd.QuickAddPicker
import app.notesmcp.android.ui.feature.quickadd.QuickAddUiState
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Quick add sets a date, priority and tag with a tap, opens notes, and can keep going with Add another. */
@RunWith(AndroidJUnit4::class)
class QuickAddToolsTest {
    @get:Rule
    val rule = createComposeRule()

    private val sent = mutableListOf<QuickAddEvent>()
    private val opened = mutableListOf<QuickAddPicker>()

    private fun show(isTask: Boolean = true, text: String = "Pay rent") = rule.setContent {
        val state = QuickAddUiState(
            text = text,
            isTask = isTask,
            parsed = QuickAddParser.parse(text, LocalDate.of(2026, 11, 24))
        )
        AppTheme(dark = false, reduceMotion = true) {
            Column { QuickAddContent(state, { sent += it }) { opened += it } }
        }
    }

    @Test
    fun theButtonsOpenTheDatePriorityAndTagPickers() {
        show()
        rule.onNodeWithText("Date").performClick()
        rule.onNodeWithText("Priority").performClick()
        rule.onNodeWithText("Tag").performClick()
        assertEquals(listOf(QuickAddPicker.DUE, QuickAddPicker.PRIORITY, QuickAddPicker.TAG), opened)
    }

    @Test
    fun aNoteHasNoDateOrPriorityButton() {
        show(isTask = false)
        rule.onNodeWithText("Date").assertDoesNotExist()
        rule.onNodeWithText("Priority").assertDoesNotExist()
        rule.onNodeWithText("Tag").assertIsDisplayed()
    }

    @Test
    fun addDetailsOpensTheNotesField() {
        show()
        rule.onNodeWithText("Notes").assertDoesNotExist()
        rule.onNodeWithText("Add details").performClick()
        rule.onNodeWithText("Notes").assertIsDisplayed()
        rule.onNodeWithText("Add details").assertDoesNotExist()
    }

    @Test
    fun addAnotherSavesAndKeepsGoing() {
        show()
        rule.onNodeWithText("Add another").performClick()
        assertEquals(listOf<QuickAddEvent>(QuickAddEvent.SaveAndAddAnother), sent)
    }

    @Test
    fun theChipHintWaitsForAChip() {
        show()
        rule.onNodeWithText("Tap a chip to keep its words as text.").assertDoesNotExist()
    }

    @Test
    fun aRecognisedWordBringsItsChipAndTheHint() {
        show(text = "Pay rent #home")
        rule.onNodeWithText("Tap a chip to keep its words as text.").assertIsDisplayed()
    }
}
