package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.snap
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.toSize
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch

private val SEGMENT_HEIGHT = 28.dp
private val SEGMENT_PADDING = 2.dp
private val UNDERLINE_HEIGHT = 2.dp
private val UNDERLINE_INSET = 8.dp
private val FAB_ELEVATION = 4.dp
private val EDGE_FADE_WIDTH = 24.dp

/** Which sides of a sideways-scrolling strip still hide content. */
data class ScrollEdges(val start: Boolean, val end: Boolean)

fun scrollEdges(value: Int, max: Int): ScrollEdges = ScrollEdges(start = value > 0, end = value < max)

/** Fades the strip into [color] on each side that still hides content, since its scrollbar is not shown. */
private fun Modifier.edgeFades(edges: ScrollEdges, color: Color, width: Float): Modifier = drawWithContent {
    drawContent()
    val fadeSize = size.copy(width = width)
    if (edges.start) {
        drawRect(Brush.horizontalGradient(listOf(color, Color.Transparent), 0f, width), size = fadeSize)
    }
    if (edges.end) {
        val left = size.width - width
        val brush = Brush.horizontalGradient(listOf(Color.Transparent, color), left, size.width)
        drawRect(brush, topLeft = Offset(left, 0f), size = fadeSize)
    }
}

/** One entry of a [TabStrip]: label plus an optional count. */
data class TabItem(
    val key: String,
    val label: String,
    val count: Int? = null,
    /** What waits for you there, said aloud as this sentence; it is drawn in the waiting colour. */
    val countNeedsYou: String? = null
)

/**
 * Tabs on one line that scroll sideways, with the selected tab kept in view; it gets a 2 dp ink underline.
 * One line keeps the first list row high on a phone instead of wrapping into a second row of tabs.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun TabStrip(
    tabs: List<TabItem>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    val slots = remember { mutableStateMapOf<String, Rect>() }
    var origin by remember { mutableStateOf(Offset.Zero) }
    Column(modifier.fillMaxWidth()) {
        val scroll = rememberScrollState()
        val edges = scrollEdges(scroll.value, scroll.maxValue)
        val fade = colors.bg
        val fadeWidth = with(LocalDensity.current) { EDGE_FADE_WIDTH.toPx() }
        Box(
            Modifier
                .fillMaxWidth()
                .edgeFades(edges, fade, fadeWidth)
                .horizontalScroll(scroll)
        ) {
            Box(Modifier.onGloballyPositioned { origin = it.positionInWindow() }) {
                Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    tabs.forEach { tab ->
                        val selected = tab.key == selectedKey
                        val requester = remember { BringIntoViewRequester() }
                        LaunchedEffect(selected) { if (selected) requester.bringIntoView() }
                        TouchTarget(
                            onClick = { onSelect(tab.key) },
                            role = Role.Tab,
                            modifier = Modifier.bringIntoViewRequester(requester).semantics { this.selected = selected }
                        ) {
                            Column(
                                Modifier.width(IntrinsicSize.Max),
                                horizontalAlignment = Alignment.CenterHorizontally
                            ) {
                                Row(
                                    Modifier.padding(horizontal = UNDERLINE_INSET),
                                    horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                                    verticalAlignment = Alignment.CenterVertically
                                ) {
                                    AppText(
                                        tab.label,
                                        style = if (selected) AppTheme.type.tabSelected else AppTheme.type.body,
                                        color = if (selected) colors.ink else colors.ink2,
                                        maxLines = 1
                                    )
                                    if (tab.count != null) {
                                        val needs = tab.countNeedsYou
                                        CountText(
                                            tab.count,
                                            if (needs == null) {
                                                Modifier
                                            } else {
                                                Modifier.semantics { contentDescription = needs }
                                            },
                                            if (needs == null) colors.ink3 else colors.wait
                                        )
                                    }
                                }
                                // The place the indicator sits; it is measured, never drawn.
                                Box(
                                    Modifier
                                        .padding(horizontal = UNDERLINE_INSET, vertical = Spacing.xs)
                                        .fillMaxWidth()
                                        .height(UNDERLINE_HEIGHT)
                                        // Unclipped, like the origin: a slot half scrolled out keeps its width.
                                        .onGloballyPositioned {
                                            slots[tab.key] = Rect(it.positionInWindow(), it.size.toSize())
                                        }
                                )
                            }
                        }
                    }
                }
                TabIndicator(selectedKey, slots[selectedKey], origin, colors.accent)
            }
        }
        Divider()
    }
}

/**
 * The 2 dp ink under the chosen tab. It moves with a graphics-layer transform (no layout per frame), slides from
 * where it was only when the chosen tab changes, and otherwise follows its slot at once: the first placement, a
 * count that changes a tab's width and scrolling the strip never animate it.
 */
@Composable
private fun TabIndicator(selectedKey: String, slot: Rect?, origin: Offset, color: Color) {
    if (slot == null) return
    val targetX = slot.left - origin.x
    val targetWidth = slot.width
    val x = remember { Animatable(targetX) }
    val width = remember { Animatable(targetWidth) }
    var shownKey by remember { mutableStateOf(selectedKey) }
    var sliding by remember { mutableStateOf(false) }
    val spec = Motion.movement<Float>(Motion.BASE, AppTheme.reduceMotion)
    LaunchedEffect(selectedKey, targetX, targetWidth) {
        if (selectedKey != shownKey) {
            shownKey = selectedKey
            sliding = true
        }
        if (sliding) {
            // The new tab's label may still re-measure while the ink travels; it retargets without snapping.
            coroutineScope {
                launch { x.animateTo(targetX, spec) }
                width.animateTo(targetWidth, spec)
            }
            sliding = false
        } else {
            x.snapTo(targetX)
            width.snapTo(targetWidth)
        }
    }
    val y = slot.top - origin.y
    val onePixel = with(LocalDensity.current) { 1f.toDp() }
    Box(
        Modifier
            .width(onePixel)
            .height(UNDERLINE_HEIGHT)
            .graphicsLayer {
                transformOrigin = TransformOrigin(0f, 0f)
                translationX = x.value
                translationY = y
                scaleX = width.value
            }
            .background(color)
            .testTag(TAB_INDICATOR_TAG)
    )
}

/** Test tag of the sliding tab indicator. */
const val TAB_INDICATOR_TAG = "tab-indicator"

/** Compact joined buttons for choosing one value (List/Board, light/dark/system); a thumb slides to the chosen one. */
@Composable
fun SegmentedControl(
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    val slots = remember { mutableStateMapOf<String, Rect>() }
    var origin by remember { mutableStateOf(Offset.Zero) }
    Box(
        modifier
            .clip(Radii.control)
            .background(colors.selected)
            .padding(SEGMENT_PADDING)
            .onGloballyPositioned { origin = it.positionInWindow() }
    ) {
        SegmentThumb(slots[selectedKey], origin, colors.surface)
        Row(horizontalArrangement = Arrangement.spacedBy(SEGMENT_PADDING)) {
            options.forEach { (key, label) ->
                val selected = key == selectedKey
                TouchTarget(
                    { onSelect(key) },
                    role = Role.RadioButton,
                    modifier = Modifier.semantics {
                        this.selected =
                            selected
                    }
                ) {
                    Box(
                        Modifier
                            .heightIn(min = SEGMENT_HEIGHT)
                            .clip(Radii.small)
                            // Measured before the padding: the thumb surrounds the whole option, not just its label.
                            .onGloballyPositioned { slots[key] = it.boundsInWindow() }
                            .padding(horizontal = Spacing.md),
                        contentAlignment = Alignment.Center
                    ) {
                        AppText(
                            label,
                            // One size in both states, so a label does not widen as it is picked.
                            style = if (selected) segmentSelected() else AppTheme.type.secondary,
                            color = if (selected) colors.ink else colors.ink2,
                            maxLines = 1
                        )
                    }
                }
            }
        }
    }
}

/** The raised chip behind the chosen option; it eases its position and width, and is placed at once the first time. */
@Composable
private fun SegmentThumb(slot: Rect?, origin: Offset, color: Color) =
    SlidingChip(slot, origin, color, Radii.small, SEGMENT_THUMB_TAG)

/** A filled shape that eases to the measured slot of the chosen entry, placed at once the first time. */
@Composable
internal fun SlidingChip(slot: Rect?, origin: Offset, color: Color, shape: Shape, tag: String) {
    if (slot == null) return
    var placed by remember { mutableStateOf(false) }
    val spec = if (placed) Motion.movement<Float>(Motion.BASE, AppTheme.reduceMotion) else snap()
    val x by animateFloatAsState(slot.left - origin.x, spec, label = "thumbX")
    val width by animateFloatAsState(slot.width, spec, label = "thumbW")
    LaunchedEffect(Unit) { placed = true }
    val density = LocalDensity.current
    Box(
        Modifier
            .offset { IntOffset(x.toInt(), (slot.top - origin.y).toInt()) }
            .size(with(density) { width.toDp() }, with(density) { slot.height.toDp() })
            .clip(shape)
            .background(color)
            .testTag(tag)
    )
}

/** Test tag of the sliding segmented-control thumb. */
const val SEGMENT_THUMB_TAG = "segment-thumb"

/** The floating add button: round, or a pill naming what it adds when [label] is given ("Add task" on a project). */
@Composable
fun Fab(iconRes: Int, description: String, onClick: () -> Unit, modifier: Modifier = Modifier, label: String? = null) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val fill by animateColorAsState(if (pressed) colors.ink2 else colors.ink, Motion.feedback(), label = "fab")
    TouchTarget(onClick, modifier, interactionSource = source, pressFeedback = false) {
        Box(
            Modifier
                .pressOffset(pressed)
                .shadow(FAB_ELEVATION, CircleShape)
                .height(Sizes.fab)
                .widthIn(min = Sizes.fab)
                .clip(CircleShape)
                .background(fill)
                .border(Sizes.hairline, colors.ink, CircleShape)
                .semantics(mergeDescendants = true) { contentDescription = description },
            contentAlignment = Alignment.Center
        ) {
            Row(
                Modifier.padding(horizontal = if (label == null) 0.dp else Spacing.lg),
                horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppIcon(iconRes, tint = colors.onInk, size = 24.dp)
                label?.let { AppText(it, color = colors.onInk, style = AppTheme.type.bodyStrong, maxLines = 1) }
            }
        }
    }
}

/** A chosen segment: the unchosen ones' 13 sp, at 500. */
@Composable
private fun segmentSelected(): TextStyle = AppTheme.type.secondary.copy(fontWeight = FontWeight.Medium)
