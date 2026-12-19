package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A page keeps what it saved (a filter, a chosen view) wherever it is drawn: either pane, or the whole width. */
@RunWith(AndroidJUnit4::class)
class RouteStatesTest {
    @get:Rule
    val rule = createComposeRule()

    private val type = DetailRoute.RecordType("p1", "Job")

    @Composable
    private fun Page(route: DetailRoute) {
        var taps by rememberSaveable { mutableIntStateOf(0) }
        val name = (route as? DetailRoute.RecordType)?.typeName ?: "Record"
        AppButton("$name tapped $taps", { taps++ })
    }

    @Test
    fun aRecordTypeKeepsItsStateWhenARecordPushesItIntoTheListPaneAndBackOut() {
        var stack by mutableStateOf<List<DetailRoute>>(listOf(type))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                val routes = rememberRouteStates(rememberSaveableStateHolder(), remember { PageStores() })
                // The same calls AppRoot makes for a wide Records screen: one function draws a route in either pane.
                val split = TwoPane.split(Destination.RECORDS, stack, 1000.dp)!!
                fun page(depth: Int, route: DetailRoute) =
                    TwoPaneSlot(routes.keyOf(depth, route)) { routes.Slot(depth, route) { Page(route) } }
                TwoPaneLayout(
                    R.string.two_pane_pick_record,
                    split.openId,
                    list = split.list?.let { page(split.listDepth, it) } ?: TwoPaneSlot("top") { AppText("Records") },
                    detail = split.detail?.let { page(stack.size, it) }
                )
            }
        }
        rule.onNodeWithText("Job tapped 0").performClick()
        rule.onNodeWithText("Job tapped 1").performClick()
        // Opening a record moves the type into the list pane; the record starts with nothing of the type's.
        stack = listOf(type, DetailRoute.Record("r1"))
        rule.onNodeWithText("Job tapped 2").assertExists()
        rule.onNodeWithText("Record tapped 0").assertExists()
        // Back moves it to the right again.
        stack = listOf(type)
        rule.onNodeWithText("Job tapped 2").assertExists()
    }
}
