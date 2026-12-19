package app.notesmcp.android.ui.designsystem.components

import androidx.compose.foundation.Image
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
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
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
