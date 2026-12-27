package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.connect.ConnectScreen
import app.notesmcp.android.ui.feature.connect.ConnectUiEvent
import app.notesmcp.android.ui.feature.connect.ConnectUiState
import app.notesmcp.android.ui.feature.connect.StepState
import app.notesmcp.android.ui.feature.connect.StepStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val DIALOG_EXIT_WAIT_MS = 3000L
private val SHORT_SCREEN = 360.dp
private val TINY_SCREEN = 140.dp

@RunWith(AndroidJUnit4::class)
class ConnectScreenTest {
    @get:Rule
    val rule = createComposeRule()

    private val events = mutableListOf<ConnectUiEvent>()

    private fun show(state: ConnectUiState) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { ConnectScreen(state, onEvent = { events += it }) }
        }
    }

    private fun steps(vararg status: StepStatus) =
        ConnectStep.entries.mapIndexed { index, step ->
            StepState(step, status.getOrElse(index) { StepStatus.PENDING })
        }

    @Test
    fun showsTitleFieldsAndHelp() {
        show(ConnectUiState())
        rule.onNodeWithText("Connect to your server").assertIsDisplayed()
        rule.onNodeWithText("Server address").assertIsDisplayed()
        rule.onNodeWithText("API key").assertIsDisplayed()
        rule.onNodeWithText("Or paste a person key", substring = true).performScrollTo().assertIsDisplayed()
    }

    @Test
    fun connectButtonSubmits() {
        show(ConnectUiState(address = "a", key = "b"))
        rule.onNodeWithText("Connect").performClick()
        assertEquals(listOf<ConnectUiEvent>(ConnectUiEvent.Submit), events)
    }

    @Test
    fun noFieldTakesTheKeyboardOnArrivalSoScanIsSeenFirst() {
        show(ConnectUiState())
        rule.onNode(hasSetTextAction() and hasContentDescription("Server address")).assertIsNotFocused()
        rule.onNode(hasSetTextAction() and hasContentDescription("API key")).assertIsNotFocused()
        rule.onNodeWithText("Scan QR code", substring = true).assertIsDisplayed()
    }

    @Test
    fun theReasonItFailedSitsRightUnderConnectAboveTheChecklist() {
        show(
            ConnectUiState(
                address = "a",
                key = "b",
                steps = steps(StepStatus.DONE, StepStatus.FAILED),
                failure = ConnectFailure.KeyRejected
            )
        )
        val connect = rule.onNodeWithText("Connect").getUnclippedBoundsInRoot().top
        val error = rule.onNodeWithText("That key was not accepted.", substring = true).getUnclippedBoundsInRoot().top
        val checklist = rule.onNodeWithText("Server answers").getUnclippedBoundsInRoot().top
        assertTrue("$connect < $error < $checklist", connect < error && error < checklist)
    }

    @Test
    fun theConnectButtonDoesNotMoveWhenTheChecklistAndErrorAppear() {
        var state by mutableStateOf(ConnectUiState(address = "a", key = "b"))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { ConnectScreen(state, onEvent = { events += it }) }
        }
        val before = rule.onNodeWithText("Connect").getUnclippedBoundsInRoot().top
        state = state.copy(steps = steps(StepStatus.DONE, StepStatus.FAILED), failure = ConnectFailure.KeyRejected)
        rule.waitForIdle()
        rule.onNodeWithText("Key accepted").assertIsDisplayed()
        assertEquals(before, rule.onNodeWithText("Connect").getUnclippedBoundsInRoot().top)
    }

    @Test
    fun anErrorScrollsIntoViewWhenTheScreenIsShort() {
        // As with the soft keyboard up: the error under Connect starts below the visible part of the screen.
        var state by mutableStateOf(ConnectUiState(address = "a", key = "b"))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.height(SHORT_SCREEN)) { ConnectScreen(state, onEvent = { events += it }) }
            }
        }
        state = state.copy(steps = steps(StepStatus.DONE, StepStatus.FAILED), failure = ConnectFailure.Unreachable)
        rule.onNodeWithText("Can't reach the server", substring = true).assertIsDisplayed()
    }

    @Test
    fun theErrorIsShownEvenWhenTheChecklistAndErrorAreTallerThanTheScreen() {
        // A keyboard leaves less room than the checklist plus the error: the error is what must come into view.
        var state by mutableStateOf(ConnectUiState(address = "a", key = "b"))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.height(TINY_SCREEN)) { ConnectScreen(state, onEvent = { events += it }) }
            }
        }
        state = state.copy(steps = steps(StepStatus.DONE, StepStatus.FAILED), failure = ConnectFailure.Unreachable)
        rule.waitForIdle()
        rule.onNodeWithText("Can't reach the server", substring = true).assertIsDisplayed()
    }

    @Test
    fun missingFieldsShowTheirMessages() {
        show(ConnectUiState(addressMissing = true, keyMissing = true))
        rule.onNodeWithText("Enter the server address.").assertIsDisplayed()
        rule.onNodeWithText("Enter your API key.").assertIsDisplayed()
    }

    @Test
    fun whileWorkingTheButtonIsDisabledAndStepsShow() {
        show(ConnectUiState(working = true, steps = steps(StepStatus.DONE, StepStatus.RUNNING)))
        rule.onNodeWithText("Connecting…").assertIsNotEnabled()
        rule.onNodeWithText("Server answers").assertIsDisplayed()
        rule.onNodeWithText("Key accepted").assertIsDisplayed()
    }

    private fun assertFailureText(failure: ConnectFailure, text: String) {
        show(ConnectUiState(failure = failure, steps = steps(StepStatus.DONE, StepStatus.FAILED)))
        rule.onNodeWithText(text, substring = true).performScrollTo().assertIsDisplayed()
    }

    @Test
    fun keyRejectedIsSaidPlainly() = assertFailureText(ConnectFailure.KeyRejected, "That key was not accepted.")

    @Test
    fun unreachableIsSaidPlainly() = assertFailureText(ConnectFailure.Unreachable, "Can't reach the server")

    @Test
    fun notNotesMcpIsSaidPlainly() = assertFailureText(
        ConnectFailure.NotNotesMcp,
        "doesn't look like a NotesMCP server"
    )

    @Test
    fun agentKeyIsRefusedWithAWayForward() = assertFailureText(
        ConnectFailure.AgentKey,
        "or paste a person key from Settings"
    )

    @Test
    fun serverTroubleIsSaidPlainly() = assertFailureText(
        ConnectFailure.ServerTrouble,
        "The server answered with an error"
    )

    @Test
    fun rateLimitShowsTheWait() = assertFailureText(ConnectFailure.RateLimited(12), "Try again in 12 s")

    @Test
    fun malformedAddressIsSaidPlainly() =
        assertFailureText(
            ConnectFailure.BadAddress(AddressResult.Reason.MALFORMED),
            "doesn't look like a server address"
        )

    @Test
    fun plainHttpToAPublicHostOffersTheOverride() {
        show(ConnectUiState(failure = ConnectFailure.BadAddress(AddressResult.Reason.PLAIN_HTTP_PUBLIC)))
        rule.onNodeWithText("Plain http://", substring = true).assertIsDisplayed()
        rule.onNodeWithText("I understand the risk", substring = true).assertIsDisplayed()
    }

    @Test
    fun theOverrideIsNotOfferedForOtherFailures() {
        show(ConnectUiState(failure = ConnectFailure.KeyRejected))
        rule.onNodeWithText("I understand the risk", substring = true).assertDoesNotExist()
    }

    @Test
    fun theKeyCanBeRevealed() {
        show(ConnectUiState(key = "nmcp_abc.def"))
        rule.onNodeWithContentDescription("Show key").performClick()
        assertEquals(listOf<ConnectUiEvent>(ConnectUiEvent.ToggleKeyVisible), events)
    }

    @Test
    fun unsentChangesOnAnotherServerAskBeforeDeleting() {
        show(ConnectUiState(address = "a", key = "b", confirmDiscard = 2))
        rule.onNodeWithText("2 changes made on this phone", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Connect and delete them").performClick()
        assertEquals(listOf<ConnectUiEvent>(ConnectUiEvent.ConfirmDiscard), events)
    }

    @Test
    fun cancellingTheQuestionKeepsTheChanges() {
        show(ConnectUiState(address = "a", key = "b", confirmDiscard = 1))
        rule.onNodeWithText("Cancel").performClick()
        // Cancel plays the dialog's short exit first, then reports.
        rule.waitUntil(timeoutMillis = DIALOG_EXIT_WAIT_MS) { events.isNotEmpty() }
        assertEquals(listOf<ConnectUiEvent>(ConnectUiEvent.CancelDiscard), events)
    }

    @Test
    fun noQuestionWithoutUnsentChanges() {
        show(ConnectUiState(address = "a", key = "b"))
        rule.onNodeWithText("Connect and delete them").assertDoesNotExist()
    }
}
