package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.click
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.GraphLayouts
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.map.GRAPH_CANVAS_TAG
import app.notesmcp.android.ui.feature.map.GraphCanvas
import app.notesmcp.android.ui.feature.map.GraphViewState
import app.notesmcp.android.ui.feature.map.GraphZoomControls
import app.notesmcp.android.ui.feature.map.rememberGraphViewState
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

// Wide enough that the graph is not shrunk to fit, so a tap lands where the boxes are drawn at full size.
private val WIDE = 1000.dp

/** The dependency graph: tapping a task's box opens that task; tapping empty space opens nothing. */
@RunWith(AndroidJUnit4::class)
class MapGraphTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val opened = mutableListOf<String>()

    private fun node(id: String) = GraphNode(id, "Task $id", TaskStatus.OPEN, null, null, 0, 0, "local")

    private fun show() {
        val layout = GraphLayouts.layered(Graph(listOf(node("a"), node("b")), listOf("a" to "b")))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                GraphCanvas(layout, { opened += it }, Modifier.requiredWidth(WIDE).height(300.dp))
            }
        }
    }

    @Test
    fun tappingATaskBoxOpensIt() {
        show()
        rule.onNodeWithTag(GRAPH_CANVAS_TAG).performTouchInput { click(Offset(40.dp.toPx(), 40.dp.toPx())) }
        rule.waitForIdle()
        assertEquals(listOf("a"), opened)
    }

    @Test
    fun tappingEmptySpaceOpensNothing() {
        show()
        rule.onNodeWithTag(GRAPH_CANVAS_TAG).performTouchInput { click(Offset(4.dp.toPx(), 280.dp.toPx())) }
        rule.waitForIdle()
        assertEquals(emptyList<String>(), opened)
    }

    @Test
    fun zoomButtonsChangeTheZoomAndFitShowsTheWholeGraph() {
        val layout = GraphLayouts.layered(Graph(listOf(node("a"), node("b")), listOf("a" to "b")))
        lateinit var view: GraphViewState
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                view = rememberGraphViewState()
                Box {
                    GraphCanvas(layout, { opened += it }, Modifier.requiredWidth(WIDE).height(300.dp), view)
                    GraphZoomControls(view)
                }
            }
        }
        assertEquals(1f, view.viewport.scale, 0.001f)
        rule.onNodeWithContentDescription("Zoom in").performClick()
        rule.waitForIdle()
        assertEquals(1.25f, view.viewport.scale, 0.001f)
        rule.onNodeWithContentDescription("Zoom out").performClick()
        rule.onNodeWithContentDescription("Fit").performClick()
        rule.waitForIdle()
        assertEquals(1f, view.viewport.scale, 0.001f)
    }
}
