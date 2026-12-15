package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.height
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppRadio
import app.notesmcp.android.ui.designsystem.components.AppSwitch
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ControlSemanticsTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(content: @androidx.compose.runtime.Composable () -> Unit) =
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { content() } }

    @Test
    fun aSwitchReportsOnAndOffAndItsNameToTalkBack() {
        show {
            AppSwitch(checked = true, onCheckedChange = {}, label = "Show done")
            AppSwitch(checked = false, onCheckedChange = {}, label = "Assigned to me")
        }
        rule.onNodeWithContentDescription("Show done").assertIsOn()
        rule.onNodeWithContentDescription("Assigned to me").assertIsOff()
    }

    @Test
    fun aSwitchStillTogglesWhenTapped() {
        var value = false
        show { AppSwitch(checked = value, onCheckedChange = { value = it }, label = "Show done") }
        rule.onNodeWithContentDescription("Show done").performClick()
        assertTrue(value)
    }

    @Test
    fun aSwitchRowIsOneTallTargetThatToggles() {
        var value = false
        show { SwitchRow("Review agent deletes", checked = value, onCheckedChange = { value = it }) }
        val row = rule.onNodeWithContentDescription("Review agent deletes")
        row.assertIsOff()
        row.assertHeightIsAtLeast(Sizes.listRow)
        row.performClick()
        assertTrue(value)
    }

    @Test
    fun aSwitchRowWithAHintTogglesFromItsLabelOrItsHint() {
        var value by mutableStateOf(false)
        show {
            SwitchRow(
                "Black when dark",
                checked = value,
                onCheckedChange = { value = it },
                hint = "Light or dark follows this phone's setting."
            )
        }
        rule.onNodeWithText("Light or dark follows this phone's setting.", substring = true).performClick()
        assertTrue(value)
        rule.onNodeWithContentDescription("Black when dark").assertIsOn()
    }

    @Test
    fun aCheckboxReportsCheckedAndNotChecked() {
        show {
            AppCheckbox(checked = true, onCheckedChange = {}, label = "Allow plain http")
            AppCheckbox(checked = false, onCheckedChange = {}, label = "Other")
        }
        rule.onNodeWithContentDescription("Allow plain http").assertIsOn()
        rule.onNodeWithContentDescription("Other").assertIsOff()
    }

    @Test
    fun aRadioReportsSelectedAndNotSelected() {
        show {
            AppRadio(selected = true, onClick = {}, label = "Daily")
            AppRadio(selected = false, onClick = {}, label = "Weekly")
        }
        rule.onNodeWithContentDescription("Daily").assertIsSelected()
        rule.onNodeWithContentDescription("Weekly").assertIsNotSelected()
    }

    @Test
    fun aTextFieldIsNamedAndAnErrorIsAnnouncedAsAFieldError() {
        show {
            AppTextField("", {}, label = "Server address", error = "Enter an address that starts with http")
        }
        rule.onNodeWithContentDescription("Server address").assertExists()
        rule.onNode(SemanticsMatcher.keyIsDefined(SemanticsProperties.Error)).assertExists()
    }

    @Test
    fun aTextFieldWithoutAnErrorAnnouncesNone() {
        show { AppTextField("", {}, label = "Server address") }
        rule.onNode(SemanticsMatcher.keyIsDefined(SemanticsProperties.Error)).assertDoesNotExist()
    }

    @Test
    fun anUnavailableControlOffersToExplainWhy() {
        var explained = 0
        show { Guarded(available = false, onTapUnavailable = { explained++ }) { AppButton("Complete", {}) } }
        val unavailable = rule.onNode(SemanticsMatcher.keyIsDefined(SemanticsProperties.StateDescription))
        val label = unavailable.fetchSemanticsNode().config[SemanticsActions.OnClick].label
        assertEquals("Hear why this is unavailable", label)
        unavailable.performClick()
        assertEquals(1, explained)
    }

    @Test
    fun anAvailableControlHasNoExplainAction() {
        show { Guarded(available = true, onTapUnavailable = {}) { AppButton("Complete", {}) } }
        rule.onNode(SemanticsMatcher.keyIsDefined(SemanticsProperties.StateDescription)).assertDoesNotExist()
    }

    @Test
    fun aChipGrowsWithLargeTextInsteadOfClipping() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Column {
                    Chip("Normal text chip", trailing = "12")
                    CompositionLocalProvider(LocalDensity provides Density(2f, fontScale = 2f)) {
                        Chip("Large text chip", trailing = "12")
                    }
                }
            }
        }
        val normal = rule.onNodeWithText("Normal text chip").getUnclippedBoundsInRoot().height
        val large = rule.onNodeWithText("Large text chip").getUnclippedBoundsInRoot().height
        assertTrue("text at 200% is taller than at 100%", large > normal)
    }

    @Test
    fun aButtonKeepsItsMinimumHeightAtLargeText() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                CompositionLocalProvider(LocalDensity provides Density(2f, fontScale = 2f)) {
                    AppButton("Save changes", {})
                }
            }
        }
        rule.onNodeWithText("Save changes").assertHeightIsAtLeast(Sizes.control)
    }

    @Test
    fun aRemovableTagsXTargetNeverCoversItsLabel() {
        var opened = 0
        var removed = 0
        show {
            Chip("#urgent", onClick = { opened++ }, onRemove = { removed++ }, removeDescription = "Remove tag #urgent")
        }
        val label = rule.onNodeWithText("#urgent", useUnmergedTree = true).getUnclippedBoundsInRoot()
        val x = rule.onNodeWithContentDescription("Remove tag #urgent").assertHeightIsAtLeast(Sizes.touchTarget)
        val target = x.getUnclippedBoundsInRoot()
        assertTrue(
            "x target starts at ${target.left}, label ends at ${label.right}",
            target.left.value >= label.right.value - 0.5f
        )
        assertTrue("x target is ${target.width} wide", target.width.value >= Sizes.touchTarget.value - 0.5f)
        x.performClick()
        assertEquals(1 to 0, removed to opened)
    }
}
