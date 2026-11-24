package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.notes.notesContent
import app.notesmcp.android.ui.feature.today.TodayScreen
import app.notesmcp.android.ui.feature.today.TodayUiState
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class EmptyStateActionTest {
    @get:Rule
    val rule = createComposeRule()

    private var opened = 0

    private fun today(canAdd: Boolean) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalQuickAdd provides if (canAdd) ({ opened++ }) else null) {
                TodayScreen(
                    TodayUiState.Empty(LocalDate.of(2026, 11, 14), Freshness.JustNow, refreshing = false),
                    onEvent = {}
                )
            }
        }
    }

    private fun notes(canAdd: Boolean, filter: String = "") = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalQuickAdd provides if (canAdd) ({ opened++ }) else null) {
                LazyColumn { notesContent(emptyList(), LocalDate.of(2026, 11, 14), filter, {}, {}) }
            }
        }
    }

    @Test
    fun anEmptyTodayOffersToAddATaskAndOpensQuickAdd() {
        today(canAdd = true)
        rule.onNodeWithText("Add a task").performClick()
        assertEquals(1, opened)
    }

    @Test
    fun aViewOnlyKeyIsNotOfferedAnAddButton() {
        today(canAdd = false)
        rule.onNodeWithText("Nothing to do today").assertExists()
        rule.onNodeWithText("Add a task").assertDoesNotExist()
    }

    @Test
    fun anEmptyNotesListOffersToAddANote() {
        notes(canAdd = true)
        rule.onNodeWithText("Add a note").performClick()
        assertEquals(1, opened)
    }

    @Test
    fun aViewOnlyKeyGetsNoAddNoteButton() {
        notes(canAdd = false)
        rule.onNodeWithText("Add a note").assertDoesNotExist()
    }
}
