package app.notesmcp.android.ui.feature.settings

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PalettePickerTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun pickingAPaletteSavesItAndRedrawsTheAppInIt() {
        val chosen = mutableListOf<Palette>()
        var current by mutableStateOf(Palette.GRAPHITE)
        rule.setContent {
            AppTheme(palette = current, dark = false, reduceMotion = true) {
                SettingsScreen(
                    SettingsUiState(),
                    {},
                    palette = PaletteChoice(current, { picked ->
                        chosen += picked
                        current = picked
                        AppResult.Success(Unit)
                    })
                )
            }
        }
        rule.onNodeWithText("Grey with one blue accent. Saved for every device you sign in from.")
            .performScrollTo()
            .assertIsDisplayed()
        rule.onNodeWithText("Console").performClick()
        rule.waitForIdle()
        assertEquals(listOf(Palette.CONSOLE), chosen)
        rule.onNodeWithText(
            "Stone grey with a rose-red accent, serif titles and mono labels. Saved for every device you sign in from."
        ).assertIsDisplayed()
    }

    @Test
    fun blackWhenDarkSaysLightOrDarkFollowsThePhoneAndSwitches() {
        val events = mutableListOf<LocalSettingsEvent>()
        rule.setContent {
            AppTheme(dark = true, reduceMotion = true) {
                SettingsScreen(
                    SettingsUiState(),
                    {},
                    local = LocalSettingsUiState(),
                    onLocal = { events += it },
                    palette = PaletteChoice(Palette.GRAPHITE, { AppResult.Success(Unit) })
                )
            }
        }
        rule.onNodeWithText(
            "Light or dark follows this phone's setting. On: dark mode uses a black page, which uses less power on " +
                "OLED screens."
        ).performScrollTo().assertIsDisplayed()
        rule.onNodeWithContentDescription("Black when dark").performScrollTo().performClick()
        rule.waitForIdle()
        assertEquals(listOf(LocalSettingsEvent.SetBlackWhenDark(true)), events)
    }

    @Test
    fun offlineThePaletteReadsAsInformationNotAControl() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                SettingsScreen(
                    SettingsUiState(),
                    {},
                    palette = PaletteChoice(Palette.PAPER, null, R.string.error_needs_connection)
                )
            }
        }
        rule.onNodeWithText("Paper").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Console").assertDoesNotExist()
    }
}
