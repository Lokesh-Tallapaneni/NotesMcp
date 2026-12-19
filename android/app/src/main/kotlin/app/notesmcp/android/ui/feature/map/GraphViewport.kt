package app.notesmcp.android.ui.feature.map

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Row
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.center
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes

internal const val MIN_ZOOM = 0.3f
internal const val MAX_ZOOM = 3f

/** One press of Zoom in or Zoom out, the web map's step. */
internal const val ZOOM_STEP = 1.25f

/** Fit centres the graph: half the spare room on each side. */
private const val CENTRE = 2

/** How the graph is shown: its zoom and how far it is moved, in screen pixels. The pinch and the buttons share it. */
data class GraphViewport(val scale: Float = 1f, val pan: Offset = Offset.Zero) {
    /** Zoomed by [factor], keeping the graph point under [center] (on screen) where it is. */
    fun zoomed(factor: Float, center: Offset): GraphViewport {
        val next = (scale * factor).coerceIn(MIN_ZOOM, MAX_ZOOM)
        return GraphViewport(next, (pan - center) * (next / scale) + center)
    }

    fun moved(by: Offset): GraphViewport = copy(pan = pan + by)

    /** The part of the graph a [screen] of this size shows, in graph coordinates. */
    fun visible(screen: Size): Rect = Rect(-pan / scale, Size(screen.width / scale, screen.height / scale))

    companion object {
        /** The whole graph on [screen], centred, and never drawn larger than full size. */
        fun fit(content: Size, screen: Size): GraphViewport {
            if (content.width <= 0f || content.height <= 0f) return GraphViewport()
            val scale = minOf(screen.width / content.width, screen.height / content.height).coerceIn(MIN_ZOOM, 1f)
            val left = ((screen.width - content.width * scale) / CENTRE).coerceAtLeast(0f)
            val top = ((screen.height - content.height * scale) / CENTRE).coerceAtLeast(0f)
            return GraphViewport(scale, Offset(left, top))
        }
    }
}

/** The graph's viewport with what Fit needs: the canvas and graph sizes, set as the canvas is laid out. */
@Stable
class GraphViewState {
    var viewport by mutableStateOf(GraphViewport())
    internal var screen by mutableStateOf(Size.Zero)
    internal var content by mutableStateOf(Size.Zero)

    fun zoomIn() {
        viewport = viewport.zoomed(ZOOM_STEP, screen.center)
    }

    fun zoomOut() {
        viewport = viewport.zoomed(1 / ZOOM_STEP, screen.center)
    }

    fun fit() {
        viewport = GraphViewport.fit(content, screen)
    }
}

@Composable
fun rememberGraphViewState(): GraphViewState = remember { GraphViewState() }

/** Zoom out, Zoom in and Fit, the web map's buttons, beside the List or Graph switch. */
@Composable
fun GraphZoomControls(state: GraphViewState, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    Row(
        modifier
            .clip(Radii.control)
            .background(colors.surface)
            .border(Sizes.hairline, colors.line, Radii.control)
    ) {
        HeaderIconButton(R.drawable.ic_minus, stringResource(R.string.map_zoom_out), state::zoomOut)
        HeaderIconButton(R.drawable.ic_plus, stringResource(R.string.map_zoom_in), state::zoomIn)
        HeaderIconButton(R.drawable.ic_fit, stringResource(R.string.map_zoom_fit), state::fit)
    }
}
