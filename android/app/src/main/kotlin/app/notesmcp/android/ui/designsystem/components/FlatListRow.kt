package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.statusGlyph
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * Text layouts for the flat rows of one list, kept in a bounded LRU keyed by text, style, line limit and width. A
 * list measures its next rows ahead of time on a background thread ([warmRow]); a row then only looks its layouts
 * up. Thread-safe; the measurer keeps no cache of its own.
 */
class RowTextCache(private val measurer: TextMeasurer, private val capacity: Int = ROW_TEXT_CACHE) {
    private data class Key(val text: AnnotatedString, val style: TextStyle, val maxLines: Int, val width: Int)

    private val layouts = object : LinkedHashMap<Key, TextLayoutResult>(capacity, LOAD_FACTOR, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Key, TextLayoutResult>?) = size > capacity
    }

    /** The width the list's rows were last drawn at, in px; 0 until one is drawn. */
    @Volatile
    var rowWidth: Int = 0

    fun measure(text: String, style: TextStyle, maxLines: Int, width: Int): TextLayoutResult =
        measure(AnnotatedString(text), style, maxLines, width)

    /** The same for text with spans (the meta line's id in the mono face). */
    fun measure(text: AnnotatedString, style: TextStyle, maxLines: Int, width: Int): TextLayoutResult {
        val key = Key(text, style, maxLines, width)
        synchronized(layouts) { layouts[key] }?.let { return it }
        val layout = measurer.measure(
            text,
            style,
            TextOverflow.Ellipsis,
            maxLines = maxLines,
            constraints = Constraints(maxWidth = width)
        )
        synchronized(layouts) { layouts[key] = layout }
        return layout
    }

    /** Drops every layout: a new density, font scale or theme changes them all. */
    fun clear() = synchronized(layouts) { layouts.clear() }
}

/** The cache every flat row of the current list shares; null measures without one. */
val LocalRowTextCache = staticCompositionLocalOf<RowTextCache?> { null }

/** Layouts a list keeps: a few screens of titles, metas and tags. Bounded so long scrolling cannot grow it. */
const val ROW_TEXT_CACHE = 256

/** The widest text a flat row may need, in px, before it is known (rows clamp to their real width). */
private const val UNBOUNDED_WIDTH = 4096
private const val LOAD_FACTOR = 0.75f

/** The list-wide cache for the flat rows of one list, cleared when density, font scale or theme changes. */
@Composable
fun rememberRowTextCache(): RowTextCache {
    val measurer = rememberTextMeasurer(cacheSize = 0)
    val density = LocalDensity.current
    val colors = AppTheme.colors
    return remember(measurer, density, colors) { RowTextCache(measurer) }
}

private const val SEPARATOR = " · "
private val TAG_PADDING_X = Spacing.xs
private val BADGE_PADDING_X = 6.dp
private val TAG_PADDING_Y = 1.dp

/** The text styles of one flat row. */
class RowStyles internal constructor(
    internal val title: TextStyle,
    internal val meta: TextStyle,
    internal val mono: TextStyle,
    internal val titleLines: Int
)

/** The styles a flat row with [done] uses at the current font scale; the same for the row and [warmRow]. */
@Composable
fun rowStyles(done: Boolean): RowStyles {
    val colors = AppTheme.colors
    val type = AppTheme.type
    val titleLines = if (LocalDensity.current.fontScale >= LARGE_FONT_SCALE) LARGE_FONT_TITLE_LINES else 1
    return RowStyles(
        type.bodyStrong.copy(
            color = if (done) colors.ink3 else colors.ink,
            textDecoration = if (done) TextDecoration.LineThrough else TextDecoration.None
        ),
        type.caption.copy(color = colors.ink3),
        type.mono,
        titleLines
    )
}

/** What a flat row shows as text, for [content]: built the same way by the row and by [warmRow]. */
fun rowText(
    content: RowContent,
    sourceShown: Boolean,
    pendingLabel: String,
    sources: Map<String, SourceLabel>
): RowText {
    val parts = listOfNotNull(content.due).map { MetaPart(it) } + metaParts(content)
    val meta = parts.joinToString(SEPARATOR) { it.text }
    // The id is set in the mono face, as the composed row sets it, so it never reads as one more "#tag".
    var start = 0
    val mono = parts.mapNotNull { part ->
        val range = (start until start + part.text.length).takeIf { part.mono }
        start += part.text.length + SEPARATOR.length
        range
    }
    return RowText(
        content.title,
        meta,
        mono,
        pendingLabel.takeIf { content.pending },
        content.source?.takeIf { sourceShown }?.let { sourceCode(it, sources) }
    )
}

/**
 * Measures [content]'s row into [cache] at the list's last row width, off the main thread, so the frame that shows it
 * only draws. Does nothing before a row has been drawn (the width is not known yet).
 */
fun warmRow(cache: RowTextCache, text: RowText, styles: RowStyles, density: Density, circle: Boolean = false) {
    val width = cache.rowWidth.takeIf { it > 0 } ?: return
    RowParts(cache, text, styles, density, Size(width.toFloat(), 1f), circle)
}

/** What a flat row draws, worked out once per content, never per frame. */
class RowText internal constructor(
    internal val title: String,
    internal val meta: String,
    /** The parts of [meta] drawn in the mono face (the item's id). */
    internal val monoRanges: List<IntRange>,
    internal val pending: String?,
    internal val source: String?
) {
    val visible: List<AnnotatedString> =
        listOfNotNull(title, meta.ifEmpty { null }, pending, source).map { AnnotatedString(it) }
}

/**
 * The list row as one node: status glyph, title (two lines at large font), one meta line with due first, the source
 * tag and the Pending badge, all measured and drawn by this node at a height fixed by the font scale. Same look,
 * semantics and actions as [ListRow], without a tree of rows, columns and texts to compose and lay out for every new
 * row (the cost a changed filter pays for a screenful at once). Rows with an icon instead of a status use [ListRow].
 * With [completeLane] a task starts with the same 48 dp lane as [ListRow]; [onComplete] lays a tap target
 * over its glyph.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FlatListRow(
    content: RowContent,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    onLongClick: (() -> Unit)? = null,
    selected: Boolean = false,
    onComplete: (() -> Unit)? = null,
    completeLane: Boolean = onComplete != null
) {
    val colors = AppTheme.colors
    val type = AppTheme.type
    val circle = content.keepsLane(completeLane)
    val taps = content.tapsToComplete(completeLane, onComplete)
    val density = LocalDensity.current
    val cache = LocalRowTextCache.current ?: rememberRowTextCache()
    val sourceShown = content.source != null && showsSourceTag(LocalSourceCount.current)
    val pendingLabel = stringResource(R.string.row_pending_badge)
    val sources = LocalSources.current
    val text =
        remember(content, sourceShown, pendingLabel, sources) { rowText(content, sourceShown, pendingLabel, sources) }
    val styles = rowStyles(content.done)
    val height =
        remember(density, styles.titleLines) { rowHeight(density, styles.title, styles.meta, styles.titleLines) }
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val tint = when {
        selected -> colors.selected
        pressed -> colors.selected.copy(alpha = PRESSED_ALPHA)
        else -> Color.Transparent
    }
    val longLabel = if (onLongClick != null) stringResource(R.string.a11y_select) else null
    Box(
        modifier
            .fillMaxWidth()
            .height(height)
            .combinedClickable(
                interactionSource = source,
                indication = null,
                role = Role.Button,
                onLongClick = onLongClick,
                onLongClickLabel = longLabel,
                onClick = onClick
            )
            .semantics(mergeDescendants = true) {
                contentDescription = content.speakable
                // The texts the row shows, as the composed row exposed them (title, meta, badge, source tag).
                this[SemanticsProperties.Text] = text.visible
                this.selected = selected
            }
            .drawWithCache {
                cache.rowWidth = size.width.toInt()
                val parts = RowParts(cache, text, styles, this, size, circle)
                onDrawBehind {
                    drawRect(tint)
                    drawLine(colors.line, Offset(0f, size.height - 0.5f), Offset(size.width, size.height - 0.5f), 1f)
                    parts.draw(this, content.status, colors)
                }
            }
    ) {
        if (taps && onComplete != null) {
            CompleteCircle(content.title, onComplete, Modifier.align(Alignment.CenterStart))
        }
    }
}

private fun rowHeight(density: Density, title: TextStyle, meta: TextStyle, titleLines: Int) = with(density) {
    val lines = title.lineHeight.toPx() * titleLines + meta.lineHeight.toPx()
    maxOf(Sizes.listRow.toPx(), lines + (Spacing.sm * 2).toPx()).toDp()
}

/** The measured pieces of one row at one width. */
private class RowParts(
    cache: RowTextCache,
    text: RowText,
    styles: RowStyles,
    density: Density,
    size: Size,
    circle: Boolean
) {
    private val inset = with(density) { Spacing.xs.toPx() }
    private val lane = with(density) { Sizes.touchTarget.toPx() }
    private val gap = with(density) { Spacing.md.toPx() }
    private val icon = with(density) { Sizes.statusIcon.toPx() }
    private val tagPadX = with(density) { TAG_PADDING_X.toPx() }
    private val badgePadX = with(density) { BADGE_PADDING_X.toPx() }
    private val padY = with(density) { TAG_PADDING_Y.toPx() }
    private val radius = with(density) { 4.dp.toPx() }
    val pending: TextLayoutResult? = text.pending?.let {
        cache.measure(it, styles.meta.copy(fontWeight = FontWeight.Medium), 1, UNBOUNDED_WIDTH)
    }
    val source: TextLayoutResult? = text.source?.let { cache.measure(it, styles.mono, 1, UNBOUNDED_WIDTH) }
    private val trailing = listOfNotNull(
        pending?.let { it.size.width + badgePadX * 2 },
        source?.let { it.size.width + tagPadX * 2 }
    ).sumOf { (it + gap).toDouble() }.toFloat()

    // With the circle the glyph sits in the middle of its 48 dp lane and the title starts just after it, as in ListRow.
    private val glyphLeft = if (circle) (lane - icon) / 2f else inset
    private val textLeft = if (circle) lane + inset else inset + icon + gap
    private val textWidth = (size.width - textLeft - inset - trailing).toInt().coerceAtLeast(1)
    val title: TextLayoutResult = cache.measure(text.title, styles.title, styles.titleLines, textWidth)
    val meta: TextLayoutResult? = text.meta.takeIf { it.isNotEmpty() }?.let { meta ->
        val mono = SpanStyle(fontFamily = styles.mono.fontFamily)
        val spans = text.monoRanges.map { AnnotatedString.Range(mono, it.first, it.last + 1) }
        cache.measure(AnnotatedString(meta, spans), styles.meta, 1, textWidth)
    }
    private val textTop = (size.height - title.size.height - (meta?.size?.height ?: 0)) / 2f
    private val rowHeight = size.height
    private val rowWidth = size.width

    fun draw(scope: DrawScope, status: ItemStatus, colors: AppColors) = with(
        scope
    ) {
        // Laid out from the left, then mirrored right to left like the rest of the app (the circle's target too).
        val rtl = layoutDirection == LayoutDirection.Rtl
        fun x(left: Float, width: Float) = if (rtl) rowWidth - left - width else left
        translate(x(glyphLeft, icon), (rowHeight - icon) / 2f) {
            drawStatusIn(this, status, colors)
        }
        drawText(title, topLeft = Offset(x(textLeft, title.size.width.toFloat()), textTop))
        meta?.let { drawText(it, topLeft = Offset(x(textLeft, it.size.width.toFloat()), textTop + title.size.height)) }
        var right = rowWidth - inset
        source?.let { tag ->
            val w = tag.size.width + tagPadX * 2
            val h = tag.size.height + padY * 2
            right -= w
            val top = (rowHeight - h) / 2f
            val left = x(right, w)
            drawRoundRect(colors.lineStrong, Offset(left, top), Size(w, h), CornerRadius(radius), style = Stroke(1f))
            drawText(tag, color = colors.ink2, topLeft = Offset(left + tagPadX, top + padY))
            right -= gap
        }
        pending?.let { badge ->
            val w = badge.size.width + badgePadX * 2
            val h = badge.size.height + padY * 2
            right -= w
            val top = (rowHeight - h) / 2f
            val left = x(right, w)
            drawRoundRect(colors.waitSoft, Offset(left, top), Size(w, h), CornerRadius(radius))
            drawRoundRect(colors.wait, Offset(left, top), Size(w, h), CornerRadius(radius), style = Stroke(1f))
            drawText(badge, color = colors.wait, topLeft = Offset(left + badgePadX, top + padY))
        }
    }

    private fun drawStatusIn(scope: DrawScope, status: ItemStatus, colors: AppColors) {
        val color = when (status) {
            ItemStatus.OPEN, ItemStatus.PLACEHOLDER, ItemStatus.NOTE -> colors.ink3
            ItemStatus.WAITING -> colors.wait
            ItemStatus.OVERDUE -> colors.signal
            ItemStatus.DONE -> colors.positive
        }
        // The glyph is drawn in a square of the icon size, the same as StatusIcon.
        scope.drawContext.let { context ->
            val saved = context.size
            context.size = Size(icon, icon)
            scope.statusGlyph(status, color, colors.surface)
            context.size = saved
        }
    }
}
