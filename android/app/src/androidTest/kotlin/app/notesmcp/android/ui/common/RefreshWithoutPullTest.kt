package app.notesmcp.android.ui.common

import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.assertHasNoClickAction
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A list refreshes without a pull: the "Updated" footer is a Refresh button, for TalkBack, keyboard and switch. */
@RunWith(AndroidJUnit4::class)
class RefreshWithoutPullTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun theFooterRefreshesTheList() {
        var refreshes = 0
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                PullToRefreshBox(refreshing = false, onRefresh = { refreshes++ }) {
                    FreshnessFooter(Freshness.MinutesAgo(3))
                }
            }
        }
        rule.onNodeWithText("Refresh").performClick()
        assertEquals(1, refreshes)
    }

    @Test
    fun refreshIsInkNotTheAccentKeptForTheScreensMainAction() {
        var accent = androidx.compose.ui.graphics.Color.Unspecified
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                accent = AppTheme.colors.accent
                PullToRefreshBox(refreshing = false, onRefresh = {}) { FreshnessFooter(Freshness.JustNow) }
            }
        }
        val pixels = rule.onNodeWithText("Refresh").captureToImage().toPixelMap()
        val blue = (0 until pixels.width).any { x ->
            (0 until pixels.height).any { y ->
                val c = pixels[x, y]
                kotlin.math.abs(c.red - accent.red) < 0.08f &&
                    kotlin.math.abs(c.green - accent.green) < 0.08f &&
                    kotlin.math.abs(c.blue - accent.blue) < 0.08f
            }
        }
        assertEquals(false, blue)
    }

    @Test
    fun whileRefreshingTheFooterIsPlainText() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                PullToRefreshBox(refreshing = true, onRefresh = {}) { FreshnessFooter(Freshness.JustNow) }
            }
        }
        rule.onNodeWithText("Updated just now").assertHasNoClickAction()
        rule.onNodeWithText("Refresh").assertDoesNotExist()
    }

    @Test
    fun outsideARefreshableListTheFooterIsPlainText() {
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { FreshnessFooter(Freshness.JustNow) } }
        rule.onNodeWithText("Updated just now").assertHasNoClickAction()
    }
}
