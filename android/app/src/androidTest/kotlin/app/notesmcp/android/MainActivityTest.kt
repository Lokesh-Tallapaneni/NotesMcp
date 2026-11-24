package app.notesmcp.android

import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The real app starts and reaches a real screen: Connect when signed out, Today when signed in. */
@OptIn(ExperimentalTestApi::class)
@RunWith(AndroidJUnit4::class)
class MainActivityTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<MainActivity>()

    @Test
    fun launchesToConnectOrToday() {
        composeRule.waitUntil(timeoutMillis = 10_000) {
            composeRule.onAllNodes(hasText("Connect to your server")).fetchSemanticsNodes().isNotEmpty() ||
                composeRule.onAllNodes(hasText("Today")).fetchSemanticsNodes().isNotEmpty()
        }
        val onConnect = composeRule.onAllNodes(hasText("Connect to your server")).fetchSemanticsNodes().isNotEmpty()
        val onToday = composeRule.onAllNodes(hasText("Today")).fetchSemanticsNodes().isNotEmpty()
        assertTrue(onConnect || onToday)
        if (onConnect) composeRule.onNodeWithText("Connect").assertExists()
    }
}
