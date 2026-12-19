package app.notesmcp.android.ui.feature.map

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.geometry.center
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.GraphLayout
import app.notesmcp.android.domain.task.GraphPlacement
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.designsystem.icons.statusGlyph
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes

const val GRAPH_CANVAS_TAG = "map-graph"

internal const val MIN_ZOOM = 0.3f
internal const val MAX_ZOOM = 3f

/** One press of Zoom in or Zoom out, the web map's step. */
internal const val ZOOM_STEP = 1.25f
private const val NODE_WIDTH_DP = 168f
private const val NODE_HEIGHT_DP = 52f
private const val GAP_X_DP = 64f
private const val GAP_Y_DP = 12f
private const val MARGIN_DP = 16f
private const val TEXT_PADDING_DP = 8f
private const val ARROW_DP = 7f
private const val CORNER_DP = 6f
private const val BORDER_DP = 2f
private const val LINE_DP = 1.5f
private const val GLYPH_DP = 14f
private const val GLYPH_GAP_DP = 6f
private const val TITLE_LINES = 2
private const val HALF = 2

/**
 * Where things sit, in pixels: sizes are given in dp and scaled by [unit] (the screen density), so a box is as large
 * as the text it holds on any screen. [nodeHeight] already includes the text's own height and padding.
 */
internal class GraphGeometry(unit: Float, val nodeHeight: Float = NODE_HEIGHT_DP * unit) {
    val nodeWidth = NODE_WIDTH_DP * unit
    val gapX = GAP_X_DP * unit
    val gapY = GAP_Y_DP * unit
    val margin = MARGIN_DP * unit
    val padding = TEXT_PADDING_DP * unit
    val glyph = GLYPH_DP * unit

    /** Where a node's title starts: after the padding, the status glyph and its gap. */
    val textInset = padding + glyph + GLYPH_GAP_DP * unit

    fun bounds(placement: GraphPlacement): Rect {
        val left = margin + placement.column * (nodeWidth + gapX)
        val top = margin + placement.row * (nodeHeight + gapY)
        return Rect(left, top, left + nodeWidth, top + nodeHeight)
    }

    fun contentWidth(layout: GraphLayout): Float =
        2 * margin + layout.columns * nodeWidth + (layout.columns - 1).coerceAtLeast(0) * gapX

    fun contentHeight(layout: GraphLayout): Float =
        2 * margin + layout.rows * nodeHeight + (layout.rows - 1).coerceAtLeast(0) * gapY
}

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
            val left = ((screen.width - content.width * scale) / HALF).coerceAtLeast(0f)
            val top = ((screen.height - content.height * scale) / HALF).coerceAtLeast(0f)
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

/** The task under [point] (in graph pixels), or null. */
internal fun GraphLayout.nodeAt(point: Offset, geometry: GraphGeometry = GraphGeometry(1f)): GraphPlacement? =
    placements.firstOrNull { geometry.bounds(it).contains(point) }

/**
 * The dependency graph: a box per task in columns (blockers on the left), an arrow from each blocker to the task it
 * holds up. It opens at full size, so task names are readable; drag to move, pinch or [GraphZoomControls] to zoom,
 * tap a task to open it. The list view stays the accessible, searchable form.
 */
@Composable
fun GraphCanvas(
    layout: GraphLayout,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    state: GraphViewState = rememberGraphViewState()
) {
    val colors = AppTheme.colors
    val measurer = rememberTextMeasurer()
    val style = AppTheme.type.secondary.copy(color = colors.ink)
    val density = LocalDensity.current
    // Two lines of the current font, so a box is never shorter than the text it holds (large system fonts too).
    val geometry = remember(density, style) {
        val twoLines = measurer.measure(AnnotatedString("Ag\nAg"), style).size.height
        GraphGeometry(density.density, nodeHeight = twoLines + HALF * TEXT_PADDING_DP * density.density)
    }
    val description =
        pluralStringResource(R.plurals.map_graph_description, layout.placements.size, layout.placements.size)
    val byId = remember(layout) { layout.placements.associateBy { it.node.id } }
    // Titles are laid out once per graph and font, not on every frame of a pan or pinch.
    val titles = remember(layout, geometry, style) {
        layout.placements.associate { placement ->
            placement.node.id to measureTitle(measurer, placement, style, geometry)
        }
    }

    Canvas(
        modifier
            .fillMaxWidth()
            .testTag(GRAPH_CANVAS_TAG)
            .semantics { contentDescription = description }
            .onSizeChanged { size ->
                state.screen = Size(size.width.toFloat(), size.height.toFloat())
                state.content = Size(geometry.contentWidth(layout), geometry.contentHeight(layout))
            }
            .pointerInput(layout) {
                detectTransformGestures { centroid, drag, zoom, _ ->
                    // The point under the fingers stays where it is while zooming.
                    state.viewport = state.viewport.zoomed(zoom, centroid).moved(drag)
                }
            }
            .pointerInput(layout, geometry) {
                detectTapGestures { tap ->
                    val view = state.viewport
                    layout.nodeAt((tap - view.pan) / view.scale, geometry)?.let { onOpen(it.node.id) }
                }
            }
    ) {
        val view = state.viewport
        val seen = view.visible(size)
        withTransform({
            translate(view.pan.x, view.pan.y)
            scale(view.scale, view.scale, Offset.Zero)
        }) {
            layout.edges.forEach { (from, to) ->
                val a = byId[from]?.let(geometry::bounds) ?: return@forEach
                val b = byId[to]?.let(geometry::bounds) ?: return@forEach
                if (seen.overlaps(
                        Rect(
                            minOf(a.left, b.left),
                            minOf(a.top, b.top),
                            maxOf(a.right, b.right),
                            maxOf(a.bottom, b.bottom)
                        )
                    )
                ) {
                    drawEdge(a, b, colors.ink3, geometry)
                }
            }
            val paint = NodePaint(colors, geometry)
            layout.placements.forEach { placement ->
                val box = geometry.bounds(placement)
                val title = titles[placement.node.id]
                if (title != null && seen.overlaps(box)) drawNode(box, placement, title, paint)
            }
        }
    }
}

private fun DrawScope.drawEdge(from: Rect, to: Rect, color: Color, geometry: GraphGeometry) {
    val start = Offset(from.right, from.center.y)
    val end = Offset(to.left, to.center.y)
    val bend = (end.x - start.x).coerceAtLeast(geometry.gapX) / HALF
    val path = Path().apply {
        moveTo(start.x, start.y)
        cubicTo(start.x + bend, start.y, end.x - bend, end.y, end.x, end.y)
    }
    drawPath(path, color, style = Stroke(width = LINE_DP * density))
    val arrow = ARROW_DP * density
    val head = Path().apply {
        moveTo(end.x, end.y)
        lineTo(end.x - arrow, end.y - arrow / HALF)
        lineTo(end.x - arrow, end.y + arrow / HALF)
        close()
    }
    drawPath(head, color)
}

/** What a node is drawn with: the theme colours and the sizes. */
private class NodePaint(val colors: AppColors, val geometry: GraphGeometry)

private fun measureTitle(
    measurer: TextMeasurer,
    placement: GraphPlacement,
    style: TextStyle,
    geometry: GraphGeometry
): TextLayoutResult = measurer.measure(
    placement.node.title,
    style,
    overflow = TextOverflow.Ellipsis,
    maxLines = TITLE_LINES,
    constraints = Constraints(
        maxWidth = (geometry.bounds(placement).width - geometry.textInset - geometry.padding).toInt()
    )
)

private fun DrawScope.drawNode(box: Rect, placement: GraphPlacement, text: TextLayoutResult, paint: NodePaint) {
    val colors = paint.colors
    val geometry = paint.geometry
    val accent = when (placement.node.status) {
        TaskStatus.DONE -> colors.positive
        TaskStatus.OVERDUE -> colors.signal
        TaskStatus.WAITING -> colors.wait
        else -> colors.lineStrong
    }
    val corner = CornerRadius(CORNER_DP * density, CORNER_DP * density)
    drawRoundRect(colors.surface, box.topLeft, box.size, corner)
    drawRoundRect(accent, box.topLeft, box.size, corner, style = Stroke(width = BORDER_DP * density))
    // Status by shape as well as colour, the list rows' glyph, so it reads without telling colours apart.
    translate(box.left + geometry.padding, box.top + (box.height - geometry.glyph) / HALF) {
        val saved = drawContext.size
        drawContext.size = Size(geometry.glyph, geometry.glyph)
        statusGlyph(placement.node.itemStatus(), accent, colors.surface)
        drawContext.size = saved
    }
    drawText(text, topLeft = Offset(box.left + geometry.textInset, box.top + (box.height - text.size.height) / HALF))
}

/** Zoom out, Zoom in and Fit, the web map's buttons, in a corner of the graph. */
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
