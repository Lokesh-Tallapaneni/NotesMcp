package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme

private fun overflowFor(maxLines: Int) = if (maxLines == Int.MAX_VALUE) TextOverflow.Clip else TextOverflow.Ellipsis

/** Text with the design system defaults: body style, ink colour, ellipsis on overflow. */
@Composable
fun AppText(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = AppTheme.type.body,
    color: Color = AppTheme.colors.ink,
    maxLines: Int = Int.MAX_VALUE,
    textAlign: TextAlign = TextAlign.Unspecified
) {
    BasicText(
        text = text,
        modifier = modifier,
        style = style.copy(color = color, textAlign = textAlign),
        maxLines = maxLines,
        overflow = overflowFor(maxLines)
    )
}

/**
 * One line of parts joined by [separator] (a project path). When it does not fit, the middle parts fold into "…"
 * so the first part and the last, the one that tells siblings apart, stay; TalkBack still reads all of it.
 */
@Composable
fun FoldedText(
    text: String,
    separator: String,
    modifier: Modifier = Modifier,
    style: TextStyle = AppTheme.type.body,
    color: Color = AppTheme.colors.ink
) {
    val measurer = rememberTextMeasurer()
    BoxWithConstraints(modifier.clearAndSetSemantics { contentDescription = text }) {
        val width = constraints.maxWidth
        val shown = remember(text, separator, style, width) {
            foldToFit(text, separator) {
                measurer.measure(it, style, maxLines = 1, softWrap = false).size.width <= width
            }
        }
        AppText(shown, style = style, color = color, maxLines = 1)
    }
}

/**
 * [text] as it is when it [fits]; else its first part, "…", and as many of its last parts as fit (at least the last).
 * Text of fewer than three parts is returned whole, for the line's own ellipsis.
 */
internal fun foldToFit(text: String, separator: String, fits: (String) -> Boolean): String {
    if (fits(text)) return text
    val parts = text.split(separator)
    if (parts.size < FOLDABLE_PARTS) return text
    val candidates = (parts.size - 2 downTo 1).map { tail ->
        (listOf(parts.first(), FOLD) + parts.takeLast(tail)).joinToString(separator)
    }
    return candidates.firstOrNull(fits) ?: candidates.last()
}

private const val FOLD = "…"
private const val FOLDABLE_PARTS = 3

/** Styled text with spans (for search highlights). */
@Composable
fun AppRichText(
    text: AnnotatedString,
    modifier: Modifier = Modifier,
    style: TextStyle = AppTheme.type.body,
    color: Color = AppTheme.colors.ink,
    maxLines: Int = Int.MAX_VALUE
) {
    var layout by remember { mutableStateOf<TextLayoutResult?>(null) }
    BasicText(
        text = text,
        modifier = modifier.copyLinkOnLongPress(text) { layout },
        style = style.copy(color = color),
        maxLines = maxLines,
        overflow = overflowFor(maxLines),
        onTextLayout = { layout = it }
    )
}

/** A vector icon from the bundled set, tinted with a design colour. Decorative unless [description] is given. */
@Composable
fun AppIcon(
    resId: Int,
    modifier: Modifier = Modifier,
    description: String? = null,
    tint: Color = AppTheme.colors.ink2,
    size: Dp = 16.dp
) {
    Image(
        painter = painterResource(resId),
        contentDescription = description,
        modifier = modifier.size(size),
        colorFilter = ColorFilter.tint(tint)
    )
}

/** Marks a page title or section heading, so TalkBack can jump between headings. */
fun Modifier.asHeading(): Modifier = semantics { heading() }
