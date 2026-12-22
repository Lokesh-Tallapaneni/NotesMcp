package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.StatusIcon
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private const val META_SEPARATOR = " · "

/** The meta line may wrap once so the due text is never cut at large font sizes. */
private const val META_MAX_LINES = 2

/** What a task or note row shows. Built by the screen from domain data so the row has no logic. */
data class RowContent(
    val title: String,
    val status: ItemStatus,
    val meta: List<String> = emptyList(),
    /** Due or overdue text, drawn before [meta] and never the part that is cut ("5 days overdue"). */
    val due: String? = null,
    val source: String? = null,
    /** The item's id as people quote it ("#123"), in mono so it never reads as a tag; last on the meta line. */
    val ref: String? = null,
    val pending: Boolean = false,
    val done: Boolean = false,
    val speakable: String = title,
    /** Drawn instead of the status glyph for rows that are not items (a project's folder). */
    val iconRes: Int? = null,
    /** False where the glyph is decoration and not the row's kind or state (records, tags, recent changes). */
    val statusSaid: Boolean = true,
    /** A short muted word above the title (a link's type), as the web's pill. */
    val kicker: String? = null,
    /** How many lines the title may take before "…"; at large font it takes at least two. */
    val titleLines: Int = 1,
    /** Short muted text at the end of the title line (a note's date): never the part that is cut. */
    val aside: String? = null,
    /** How many lines [meta] may take; a note keeps its tags and preview to one. */
    val metaLines: Int = META_MAX_LINES,
    /** A source's own two-letter mark ("GH"), drawn instead of the status glyph on the Sources list. */
    val mark: String? = null,
    /** Set when the title is a path joined by this: a path too long for the line folds its middle, not its end. */
    val titleSeparator: String? = null,
    /** Further muted lines under [meta], each its own line in the text column (a change's other sentences). */
    val notes: List<String> = emptyList()
)

/**
 * The shared list row: 56 dp minimum, status glyph, one-line title (two at large font), a muted meta line,
 * optional source tag and pending badge, a 1 dp divider under it. Pressing tints the row with the selected colour
 * at 40%. With [completeLane] a task starts with a 48 dp lane whose circle completes it in one tap ([onComplete]);
 * without an action (selecting, done) the lane keeps its width and the glyph is only a mark.
 */
@Composable
fun ListRow(
    content: RowContent,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    onLongClick: (() -> Unit)? = null,
    selected: Boolean = false,
    /** False when the caller draws the divider itself, so it can run under something beside the row. */
    divider: Boolean = true,
    onComplete: (() -> Unit)? = null,
    completeLane: Boolean = onComplete != null
) {
    val colors = AppTheme.colors
    val circle = content.keepsLane(completeLane)
    val taps = content.tapsToComplete(completeLane, onComplete)
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val said = stringResource(content.status.label)
    val tint by animateColorAsState(
        when {
            selected -> colors.selected
            pressed -> colors.selected.copy(alpha = PRESSED_ALPHA)
            else -> Color.Transparent
        },
        Motion.feedback(),
        label = "rowTint"
    )
    TouchTarget(
        onClick,
        modifier.fillMaxWidth().semantics(mergeDescendants = true) {
            contentDescription = content.speakable
            this.selected = selected
        },
        role = Role.Button,
        interactionSource = source,
        pressFeedback = false,
        onLongClick = onLongClick,
        onLongClickLabel = if (onLongClick != null) stringResource(R.string.a11y_select) else null
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = Sizes.listRow)
                .background(tint)
                .then(if (divider) Modifier.divider(colors.line) else Modifier)
                // The circle's 48 dp lane starts at the row's edge and holds its own space before the title.
                .padding(start = if (circle) 0.dp else Spacing.xs, end = Spacing.xs)
                .padding(vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(if (circle) Spacing.xs else Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            val icon = content.iconRes
            val mark = content.mark
            when {
                mark != null -> SourceMark(mark)
                icon != null -> AppIcon(icon, tint = colors.ink2, size = Sizes.statusIcon)
                taps && onComplete != null -> CompleteCircle(content.title, onComplete) {
                    StatusIcon(content.status, description = null)
                }
                circle -> Box(Modifier.size(Sizes.touchTarget), contentAlignment = Alignment.Center) {
                    StatusIcon(content.status, description = said.takeIf { content.statusSaid })
                }
                else -> StatusIcon(content.status, description = said.takeIf { content.statusSaid })
            }
            Column(Modifier.weight(1f)) {
                content.kicker?.let { AppText(it, style = AppTheme.type.caption, color = colors.ink3, maxLines = 1) }
                val titleColor by animateColorAsState(
                    if (content.done) colors.ink3 else colors.ink,
                    Motion.feedback(Motion.BASE),
                    label = "titleColor"
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val titleStyle = AppTheme.type.bodyStrong.copy(
                        textDecoration = if (content.done) TextDecoration.LineThrough else TextDecoration.None
                    )
                    val separator = content.titleSeparator
                    if (separator != null) {
                        FoldedText(content.title, separator, Modifier.weight(1f), titleStyle, titleColor)
                    } else {
                        AppText(
                            content.title,
                            modifier = Modifier.weight(1f),
                            style = titleStyle,
                            color = titleColor,
                            maxLines = if (LocalDensity.current.fontScale >= LARGE_FONT_SCALE) {
                                maxOf(LARGE_FONT_TITLE_LINES, content.titleLines)
                            } else {
                                content.titleLines
                            }
                        )
                    }
                    content.aside?.let { aside ->
                        AppText(
                            aside,
                            modifier = Modifier.padding(start = Spacing.sm),
                            style = AppTheme.type.caption,
                            color = colors.ink3,
                            maxLines = 1
                        )
                    }
                }
                MetaLines(content.due, metaParts(content), colors.ink3, content.metaLines)
                content.notes.forEach { AppText(it, style = AppTheme.type.caption, color = colors.ink3) }
            }
            if (content.pending) PendingBadge()
            if (content.source != null && showsSourceTag(LocalSourceCount.current)) SourceTag(content.source)
        }
    }
}

/**
 * The muted line under a title. Normally due and meta share up to two lines with due first; at large font the due
 * text gets its own line with no limit, so it can never be the part that is cut.
 */
@Composable
private fun MetaLines(due: String?, meta: List<MetaPart>, color: Color, maxLines: Int) {
    val large = LocalDensity.current.fontScale >= LARGE_FONT_SCALE
    if (due != null && large) {
        AppText(due, style = AppTheme.type.caption, color = color)
        if (meta.isNotEmpty()) MetaText(meta, color, maxLines = 1)
        return
    }
    val line = listOfNotNull(due?.let { MetaPart(it) }) + meta
    if (line.isNotEmpty()) MetaText(line, color, maxLines)
}

/** One piece of a row's meta line; the item's id is drawn in mono. */
internal data class MetaPart(val text: String, val mono: Boolean = false)

/** The meta line after the due text: the row's facts, then its id. */
internal fun metaParts(content: RowContent): List<MetaPart> =
    content.meta.map { MetaPart(it) } + listOfNotNull(content.ref?.let { MetaPart(it, mono = true) })

@Composable
private fun MetaText(parts: List<MetaPart>, color: Color, maxLines: Int) {
    val mono = AppTheme.type.mono.fontFamily
    val text = buildAnnotatedString {
        parts.forEachIndexed { index, part ->
            if (index > 0) append(META_SEPARATOR)
            if (part.mono) withStyle(SpanStyle(fontFamily = mono)) { append(part.text) } else append(part.text)
        }
    }
    BasicText(
        text,
        style = AppTheme.type.caption.copy(color = color),
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis
    )
}

/** From this font scale a title may take two lines, so large text does not cut every title to a few words. */
/** From this font scale a row's title may take two lines, on the composed and the flat row alike. */
internal const val LARGE_FONT_SCALE = 1.3f
internal const val LARGE_FONT_TITLE_LINES = 2

internal fun Modifier.divider(color: Color): Modifier = drawBehind {
    val y = size.height - 0.5f
    drawLine(color, Offset(0f, y), Offset(size.width, y), strokeWidth = 1f)
}
