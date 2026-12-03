package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.junit4.ComposeContentTestRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertTrue

internal const val PHONE_WIDTH_DP = 360

/** Draws list rows in a 360 dp wide column, at the given text scale, as a phone would. */
internal fun ComposeContentTestRule.showRowsOnPhone(fontScale: Float = 1f, rows: LazyListScope.() -> Unit) =
    setContent {
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale)) {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.width(PHONE_WIDTH_DP.dp)) { LazyColumn { rows() } }
            }
        }
    }

/** A list row (the one tappable that reports "selected") is at least 56 dp tall, any other target 48 dp. */
private const val ROW_MIN_DP = 56
private const val TARGET_MIN_DP = 48

/**
 * Every tappable thing is tall enough. Width is not checked here: a Compose node reports its size clamped to its
 * parent, so overflow cannot show in its bounds (text clipping is covered by LargeFontTest).
 */
internal fun ComposeContentTestRule.assertClickablesFitAndAreFingerSized() {
    val nodes = onAllNodes(hasClickAction()).fetchSemanticsNodes()
    assertTrue("nothing clickable was drawn", nodes.isNotEmpty())
    nodes.forEach {
        val minDp = if (it.config.contains(SemanticsProperties.Selected)) ROW_MIN_DP else TARGET_MIN_DP
        assertTrue("under $minDp dp tall: ${it.boundsInRoot}", it.size.height >= minDp * density.density - 1f)
    }
}
