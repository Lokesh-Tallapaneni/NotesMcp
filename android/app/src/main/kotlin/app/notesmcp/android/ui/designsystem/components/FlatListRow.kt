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
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.statusGlyph
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One text measurer (with its layout cache) for every flat row of a list; see [FlatListRow]. */
val LocalRowTextMeasurer = staticCompositionLocalOf<TextMeasurer?> { null }

/** Rows measured by the list-wide measurer keep this many text layouts. */
const val ROW_TEXT_CACHE = 64

private const val LARGE_FONT_SCALE = 1.3f
private const val LARGE_FONT_TITLE_LINES = 2
private const val PRESSED_ALPHA = 0.4f
private const val SEPARATOR = " · "
private val TAG_PADDING_X = 5.dp
private val BADGE_PADDING_X = 6.dp
private val TAG_PADDING_Y = 1.dp

/** The text styles of one flat row. */
private class RowStyles(val title: TextStyle, val meta: TextStyle, val mono: TextStyle, val titleLines: Int)

/** What a flat row draws, worked out once per content, never per frame. */
private class RowText(val title: String, val meta: String, val pending: String?, val source: String?) {
    val visible: List<AnnotatedString> =
        listOfNotNull(title, meta.ifEmpty { null }, pending, source).map { AnnotatedString(it) }
}

/**
 * The list row as one node: status glyph, title (two lines at large font), one meta line with due first, the source
 * tag and the Pending badge, all measured and drawn by this node at a height fixed by the font scale. Same look,
 * semantics and actions as [ListRow], without a tree of rows, columns and texts to compose and lay out for every new
 * row (the cost a changed filter pays for a screenful at once). Rows with an icon instead of a status use [ListRow].
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun FlatListRow(
    content: RowContent,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    onLongClick: (() -> Unit)? = null,
    selected: Boolean = false
) {
    val colors = AppTheme.colors
    val type = AppTheme.type
    val density = LocalDensity.current
    val measurer = LocalRowTextMeasurer.current ?: rememberTextMeasurer(ROW_TEXT_CACHE)
    val titleLines = if (density.fontScale >= LARGE_FONT_SCALE) LARGE_FONT_TITLE_LINES else 1
    val sourceShown = content.source != null && showsSourceTag(LocalSourceCount.current)
    val pendingLabel = stringResource(R.string.row_pending_badge)
    val text = remember(content, sourceShown, pendingLabel) {
        RowText(
            content.title,
            (listOfNotNull(content.due) + content.meta).joinToString(SEPARATOR),
            pendingLabel.takeIf { content.pending },
            content.source?.takeIf { sourceShown }?.let(::sourceCode)
        )
    }
    val titleStyle = type.bodyStrong.copy(
        color = if (content.done) colors.ink3 else colors.ink,
        textDecoration = if (content.done) TextDecoration.LineThrough else TextDecoration.None
    )
    val metaStyle = type.caption.copy(color = colors.ink3)
    val height = remember(density, titleLines) { rowHeight(density, titleStyle, metaStyle, titleLines) }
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
                val parts =
                    RowParts(measurer, text, RowStyles(titleStyle, metaStyle, type.mono, titleLines), this, size)
                onDrawBehind {
                    drawRect(tint)
                    drawLine(colors.line, Offset(0f, size.height - 0.5f), Offset(size.width, size.height - 0.5f), 1f)
                    parts.draw(this, content.status, colors)
                }
            }
    )
}

private fun rowHeight(density: Density, title: TextStyle, meta: TextStyle, titleLines: Int) = with(density) {
    val lines = title.lineHeight.toPx() * titleLines + meta.lineHeight.toPx()
    maxOf(Sizes.listRow.toPx(), lines + (Spacing.sm * 2).toPx()).toDp()
}

/** The measured pieces of one row at one width. */
private class RowParts(measurer: TextMeasurer, text: RowText, styles: RowStyles, density: Density, size: Size) {
    private val inset = with(density) { Spacing.xs.toPx() }
    private val gap = with(density) { Spacing.md.toPx() }
    private val icon = with(density) { Sizes.statusIcon.toPx() }
    private val tagPadX = with(density) { TAG_PADDING_X.toPx() }
    private val badgePadX = with(density) { BADGE_PADDING_X.toPx() }
    private val padY = with(density) { TAG_PADDING_Y.toPx() }
    private val radius = with(density) { 4.dp.toPx() }
    val pending: TextLayoutResult? = text.pending?.let {
        measurer.measure(it, styles.meta.copy(fontWeight = FontWeight.Medium), maxLines = 1)
    }
    val source: TextLayoutResult? = text.source?.let { measurer.measure(it, styles.mono, maxLines = 1) }
    private val trailing = listOfNotNull(
        pending?.let { it.size.width + badgePadX * 2 },
        source?.let { it.size.width + tagPadX * 2 }
    ).sumOf { (it + gap).toDouble() }.toFloat()
    private val textLeft = inset + icon + gap
    private val textWidth = (size.width - textLeft - inset - trailing).toInt().coerceAtLeast(1)
    val title: TextLayoutResult = measurer.measure(
        text.title,
        styles.title,
        overflow = TextOverflow.Ellipsis,
        maxLines = styles.titleLines,
        constraints = Constraints(maxWidth = textWidth)
    )
    val meta: TextLayoutResult? = text.meta.takeIf { it.isNotEmpty() }?.let {
        measurer.measure(
            it,
            styles.meta,
            TextOverflow.Ellipsis,
            maxLines = 1,
            constraints = Constraints(maxWidth = textWidth)
        )
    }
    private val textTop = (size.height - title.size.height - (meta?.size?.height ?: 0)) / 2f
    private val rowHeight = size.height
    private val rowWidth = size.width

    fun draw(scope: DrawScope, status: ItemStatus, colors: AppColors) = with(
        scope
    ) {
        translate(inset, (rowHeight - icon) / 2f) {
            drawStatusIn(this, status, colors)
        }
        drawText(title, topLeft = Offset(textLeft, textTop))
        meta?.let { drawText(it, topLeft = Offset(textLeft, textTop + title.size.height)) }
        var right = rowWidth - inset
        source?.let { tag ->
            val w = tag.size.width + tagPadX * 2
            val h = tag.size.height + padY * 2
            right -= w
            val top = (rowHeight - h) / 2f
            drawRoundRect(colors.lineStrong, Offset(right, top), Size(w, h), CornerRadius(radius), style = Stroke(1f))
            drawText(tag, color = colors.ink2, topLeft = Offset(right + tagPadX, top + padY))
            right -= gap
        }
        pending?.let { badge ->
            val w = badge.size.width + badgePadX * 2
            val h = badge.size.height + padY * 2
            right -= w
            val top = (rowHeight - h) / 2f
            drawRoundRect(colors.waitSoft, Offset(right, top), Size(w, h), CornerRadius(radius))
            drawRoundRect(colors.wait, Offset(right, top), Size(w, h), CornerRadius(radius), style = Stroke(1f))
            drawText(badge, color = colors.wait, topLeft = Offset(right + badgePadX, top + padY))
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
