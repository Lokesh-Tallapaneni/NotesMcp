package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Column
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** What a screen reader and a thumb need: names for icon-only controls, big enough targets, honest states. */
@RunWith(AndroidJUnit4::class)
class AccessibilityTest {
    @get:Rule
    val rule = createComposeRule()

    private val rowContent =
        RowContent("Call Sam", ItemStatus.OPEN, listOf("Due today"), speakable = "Call Sam, due today")

    @Test
    fun theBackArrowHasANameAndAFingerSizedTarget() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { PageHeader("Item", onBack = {}) } }
        rule.onNodeWithContentDescription("Back").assertHeightIsAtLeast(48.dp)
    }

    @Test
    fun aRowIsOneAnnouncementAndAtLeast56dpTall() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { ListRow(rowContent, onClick = {}) } }
        rule.onNodeWithContentDescription("Call Sam, due today").assertHeightIsAtLeast(56.dp)
    }

    @Test
    fun aRowThatIsNotAnItemDoesNotCallItselfANote() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Column {
                    ListRow(RowContent("Priya", ItemStatus.NOTE, listOf("priya@example.com"), statusSaid = false), {})
                    ListRow(RowContent("Meeting notes", ItemStatus.NOTE), {})
                }
            }
        }
        rule.onAllNodesWithContentDescription("Note", useUnmergedTree = true).assertCountEquals(1)
    }

    @Test
    fun aRowThatCanBeSelectedOffersASelectActionAndReportsWhetherItIs() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ListRow(rowContent, onClick = {}, onLongClick = {}, selected = true)
            }
        }
        val node = rule.onNodeWithContentDescription("Call Sam, due today")
        node.assertIsSelected()
        node.assert(SemanticsMatcher.keyIsDefined(SemanticsActions.OnLongClick))
        val label = node.fetchSemanticsNode().config[SemanticsActions.OnLongClick].label
        assertEquals("Select", label)
    }

    @Test
    fun aRowThatIsNotSelectedSaysSo() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { ListRow(rowContent, onClick = {}, onLongClick = {}) }
        }
        rule.onNodeWithContentDescription("Call Sam, due today").assertIsNotSelected()
    }

    @Test
    fun aRowWithNoSelectionHasNoLongPressAction() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { ListRow(rowContent, onClick = {}) } }
        val config = rule.onNodeWithContentDescription("Call Sam, due today").fetchSemanticsNode().config
        assertFalse(config.contains(SemanticsActions.OnLongClick))
    }

    @Test
    fun aDimmedControlSaysItIsUnavailableAndAnswersATapWithAnExplanation() {
        var explained = 0
        var pressed = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Guarded(available = false, onTapUnavailable = { explained++ }) {
                    AppButton("Archive", { pressed++ }, enabled = false)
                }
            }
        }
        val unavailable = SemanticsMatcher.expectValue(SemanticsProperties.StateDescription, "Unavailable right now")
        rule.onNode(unavailable).assertExists()
        rule.onNodeWithText("Archive", useUnmergedTree = true).performClick()
        assertEquals(1, explained)
        assertEquals(0, pressed)
    }

    @Test
    fun aDimmedControlIsOneNamedTargetForAScreenReader() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Guarded(available = false, onTapUnavailable = {}) { AppButton("Archive", {}, enabled = false) }
            }
        }
        rule.onAllNodes(hasClickAction()).assertCountEquals(1)
        rule.onNode(hasClickAction()).assert(hasText("Archive"))
    }
}
