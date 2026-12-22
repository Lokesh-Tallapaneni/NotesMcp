package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.LocalToastTurn
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.components.ToastTurn
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Two toast hosts on one screen show one toast at a time: the newer replaces the older, whose notice is dropped. */
@RunWith(AndroidJUnit4::class)
class OneToastAtATimeTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun theNewerToastReplacesTheOtherHostsToast() {
        var chat by mutableStateOf<ToastMessage?>(ToastMessage(1, "Sent"))
        var catalog by mutableStateOf<ToastMessage?>(null)
        val dismissed = mutableListOf<Long>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                CompositionLocalProvider(LocalToastTurn provides ToastTurn()) {
                    Box {
                        ToastHost(chat, {
                            dismissed += it
                            chat = null
                        })
                        ToastHost(catalog, { catalog = null })
                    }
                }
            }
        }
        rule.onNodeWithText("Sent").assertExists()
        // Both hosts number their own notices, so the same id from the other host is still a new toast.
        catalog = ToastMessage(1, "Archived: Planner")
        rule.waitForIdle()
        rule.onNodeWithText("Archived: Planner").assertExists()
        rule.onNodeWithText("Sent").assertDoesNotExist()
        assertEquals(listOf(1L), dismissed)
    }
}
