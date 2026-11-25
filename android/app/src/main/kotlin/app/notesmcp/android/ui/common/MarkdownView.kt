package app.notesmcp.android.ui.common

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
import app.notesmcp.android.domain.format.MarkdownSpan
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val SAFE_LINK = Regex("^(https?://|mailto:|tel:)", RegexOption.IGNORE_CASE)

/**
 * Only web, mail and phone links are made tappable (each opens an app that asks before acting); anything else
 * (javascript:, data:, intent:, file:) stays plain text.
 */
fun isSafeLink(url: String): Boolean = SAFE_LINK.containsMatchIn(url)

@Composable
private fun inline(text: String): AnnotatedString {
    val colors = AppTheme.colors
    val mono = AppTheme.type.mono.fontFamily
    return buildAnnotatedString {
        Markdown.spans(text).forEach { span -> appendSpan(span, colors.selected, mono, colors.ink) }
    }
}

private fun AnnotatedString.Builder.appendSpan(
    span: MarkdownSpan,
    codeBackground: Color,
    mono: FontFamily?,
    ink: Color
) {
    val style = SpanStyle(
        fontWeight = if (span.bold) FontWeight.SemiBold else null,
        fontStyle = if (span.italic) FontStyle.Italic else null,
        fontFamily = if (span.code) mono else null,
        background = if (span.code) codeBackground else Color.Unspecified
    )
    val link = span.link
    if (link != null && isSafeLink(link)) {
        withLink(
            LinkAnnotation.Url(link, TextLinkStyles(SpanStyle(color = ink, textDecoration = TextDecoration.Underline)))
        ) {
            withStyle(style) { append(span.text) }
        }
    } else {
        withStyle(style) { append(if (link != null) "${span.text} ($link)" else span.text) }
    }
}

/** A note body drawn natively from its Markdown. Lists, quotes, code and emphasis; raw HTML stays text. */
@Composable
fun MarkdownView(body: String, modifier: Modifier = Modifier, checklist: Checklist? = null) {
    Column(
        modifier.fillMaxWidth().padding(horizontal = Spacing.lg),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        Markdown.blocks(body).forEach { block -> BlockView(block, checklist) }
    }
}

/** Lets the reader tick a checkbox item: [onTick] gets the body line and the new state. Null = read only. */
class Checklist(val available: Boolean, val onExplain: () -> Unit, val onTick: (line: Int, checked: Boolean) -> Unit)

@Composable
private fun TaskItem(block: MarkdownBlock.Task, checklist: Checklist?) {
    Row(
        Modifier.padding(start = Spacing.lg * block.depth),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (checklist == null) {
            AppCheckbox(block.checked, {}, enabled = false)
        } else {
            Guarded(checklist.available, checklist.onExplain) {
                AppCheckbox(block.checked, { checklist.onTick(block.line, it) }, enabled = checklist.available)
            }
        }
        AppRichText(
            inline(block.text),
            style = AppTheme.type.reading.copy(
                textDecoration = if (block.checked) TextDecoration.LineThrough else TextDecoration.None
            )
        )
    }
}

/** One block of a body on its own, for lists that draw a long body lazily, block by block. */
@Composable
fun MarkdownBlockView(block: MarkdownBlock, checklist: Checklist?, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth().padding(horizontal = Spacing.lg)) { BlockView(block, checklist) }
}

@Composable
private fun BlockView(block: MarkdownBlock, checklist: Checklist?) {
    val colors = AppTheme.colors
    when (block) {
        is MarkdownBlock.Heading -> AppRichText(
            inline(block.text),
            style = if (block.level <= 2) AppTheme.type.sectionTitle else AppTheme.type.dialogTitle
        )
        is MarkdownBlock.Paragraph -> AppRichText(inline(block.text), style = AppTheme.type.reading)
        is MarkdownBlock.Task -> TaskItem(block, checklist)
        is MarkdownBlock.Bullet -> Row(Modifier.padding(start = Spacing.lg * block.depth)) {
            AppText("•", modifier = Modifier.width(Spacing.lg), style = AppTheme.type.reading, color = colors.ink3)
            AppRichText(inline(block.text), style = AppTheme.type.reading)
        }
        is MarkdownBlock.Numbered -> Row {
            AppText(
                "${block.number}.",
                modifier = Modifier.width(Spacing.xl),
                style = AppTheme.type.reading,
                color = colors.ink3
            )
            AppRichText(inline(block.text), style = AppTheme.type.reading)
        }
        is MarkdownBlock.Quote -> Row {
            Box(Modifier.width(Sizes.focusRing).height(Spacing.xl).background(colors.lineStrong))
            AppRichText(
                inline(block.text),
                modifier = Modifier.padding(start = Spacing.md),
                style = AppTheme.type.reading,
                color = colors.ink2
            )
        }
        is MarkdownBlock.Code -> Column(
            Modifier.fillMaxWidth().clip(
                Radii.control
            ).background(colors.selected).horizontalScroll(rememberScrollState()).padding(Spacing.md)
        ) {
            BasicText(block.text, style = AppTheme.type.mono.copy(color = colors.ink))
        }
        MarkdownBlock.Rule -> Box(Modifier.fillMaxWidth().height(Sizes.hairline).background(colors.line))
    }
}
