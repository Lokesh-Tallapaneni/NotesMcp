package app.notesmcp.android.ui.feature.queue

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.outbox.ActionKind
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.OutboxAction
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The send queue at large font keeps every button, says an empty list like other lists, and answers Retry. */
@RunWith(AndroidJUnit4::class)
class QueueFeedbackTest {
    @get:Rule
    val rule = createComposeRule()

    private val maybe =
        OutboxAction(4, ActionKind.ITEM, "Buy milk", "local:4", ActionState.PENDING, Problem.MaybeExists, 1, true)

    @Test
    fun threeButtonsWrapInsteadOfClippingDiscardAtLargeFont() {
        rule.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, fontScale = 1.6f)) {
                AppTheme(dark = false, reduceMotion = true) {
                    QueueScreen(QueueUiState(listOf(maybe)), {}, {}, Modifier.width(360.dp))
                }
            }
        }
        rule.onNodeWithText("Discard").assertIsDisplayed()
    }

    @Test
    fun anEmptyQueueIsAnEmptyState() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { QueueScreen(QueueUiState(), {}, {}) }
        }
        rule.onNodeWithText("Everything has been sent.").assertIsDisplayed()
    }

    @Test
    fun retryAndSaveAreSaidByName() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                QueueScreen(
                    QueueUiState(listOf(maybe), notice = QueueNotice(1, QueueNotice.Kind.RETRYING, "Buy milk")),
                    {},
                    {}
                )
            }
        }
        rule.onNodeWithText("Trying again: Buy milk").assertIsDisplayed()
    }
}
