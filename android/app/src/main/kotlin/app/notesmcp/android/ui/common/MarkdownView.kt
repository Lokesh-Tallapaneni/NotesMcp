package app.notesmcp.android.ui.common

import android.graphics.Bitmap
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.BaselineShift
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.em
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
import app.notesmcp.android.domain.format.MarkdownSpan
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppRichText
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val SAFE_LINK = Regex("^(https?://|mailto:|tel:)", RegexOption.IGNORE_CASE)

/**
 * Only web, mail and phone links are made tappable (each opens an app that asks before acting); anything else
 * (javascript:, data:, intent:, file:) stays plain text.
 */
fun isSafeLink(url: String): Boolean = SAFE_LINK.containsMatchIn(url)

private val WEB_LINK = Regex("^https?://\\S+$", RegexOption.IGNORE_CASE)

/** An item's link to its source page opens in the browser only when it is a plain web address (as NM.safeUrl). */
fun isWebLink(url: String): Boolean = WEB_LINK.matches(url)

@Composable
private fun inline(text: String): AnnotatedString {
    val colors = AppTheme.colors
    val code = AppTheme.type.codeInline
    val wiki = LocalWikiLinks.current
    val refs = LocalItemRefs.current
    val files = LocalAttachmentLinks.current
    // Built once per text and look, so a streamed chat answer does not rebuild every finished paragraph per token.
    return remember(text, colors, code, wiki, refs, files) {
        buildAnnotatedString {
            val look = InlineLook(colors.selected, code, colors.accent, colors.accentSoft)
            Markdown.spans(text).forEach { span -> appendSpan(span, look, Opens(wiki, refs, files)) }
        }
    }
}

private class InlineLook(val codeBackground: Color, val code: TextStyle, val accent: Color, val accentSoft: Color)

private fun InlineLook.styleOf(span: MarkdownSpan) = SpanStyle(
    fontWeight = if (span.bold) FontWeight.SemiBold else null,
    fontStyle = if (span.italic) FontStyle.Italic else null,
    fontFamily = if (span.code) code.fontFamily else null,
    fontSize = if (span.code) code.fontSize else TextUnit.Unspecified,
    background = if (span.code) codeBackground else Color.Unspecified
)

/** The title a rendered body sits under (an item or note page), as the web's phone title. */
internal fun titleStyle(type: AppTypography): TextStyle = type.pageTitle

/** Body headings take the web's roles (claudedocs/typography.md), so none is as large as the title. */
internal fun headingStyle(level: Int, type: AppTypography): TextStyle = when {
    level <= LAST_HEADING_LEVEL -> type.heading
    level == SUBHEADING_LEVEL -> type.subheading
    else -> type.bodyStrong
}

private const val LAST_HEADING_LEVEL = 2
private const val SUBHEADING_LEVEL = 3

/** What a tap on an in-app link opens; a null one leaves its links as plain text. */
private class Opens(val wiki: ((String) -> Unit)?, val refs: ItemRefLinks?, val files: ((String, String) -> Unit)?)

private fun AnnotatedString.Builder.appendSpan(span: MarkdownSpan, look: InlineLook, opens: Opens) {
    val style = look.styleOf(span)
    val linkStyle = TextLinkStyles(SpanStyle(color = look.accent, textDecoration = TextDecoration.Underline))
    if (appendInApp(span, style, linkStyle, opens)) return
    val link = span.link
    when {
        span.note != null -> withStyle(SpanStyle(baselineShift = BaselineShift.Superscript, fontSize = NOTE_SIZE)) {
            append(span.note)
        }
        // A mention names a person; there is nothing to open, so it is never a link. Colour and tint set it
        // apart, so it keeps the text's weight.
        span.mention != null -> withStyle(
            style.merge(SpanStyle(color = look.accent, background = look.accentSoft))
        ) {
            append(span.text)
        }
        link != null && isSafeLink(link) -> withLink(LinkAnnotation.Url(link, linkStyle)) {
            withStyle(style) { append(span.text) }
        }
        else -> withStyle(style) { append(if (link != null) "${span.text} ($link)" else span.text) }
    }
}

/** Attachment, wiki and item-number links open inside the app and never become a URL; true when [span] was one. */
private fun AnnotatedString.Builder.appendInApp(
    span: MarkdownSpan,
    style: SpanStyle,
    linkStyle: TextLinkStyles,
    opens: Opens
): Boolean {
    val attachment = span.link?.let(::attachmentIdOf)
    val target = span.wiki
    val refItem = span.ref?.let { opens.refs?.ids?.get(it) }
    val openRef = opens.refs?.open
    val wiki = opens.wiki
    when {
        attachment != null -> appendAttachment(span.text, style, linkStyle, attachment, opens.files)
        target != null && wiki != null ->
            withLink(LinkAnnotation.Clickable("wiki", linkStyle) { wiki(target) }) { append(span.text) }
        target != null -> append(span.text)
        // A ref in bold or italic keeps that style inside its link.
        refItem != null && openRef != null ->
            withLink(LinkAnnotation.Clickable("ref", linkStyle) { openRef(refItem) }) {
                withStyle(style) { append(span.text) }
            }
        else -> return false
    }
    return true
}

private fun AnnotatedString.Builder.appendAttachment(
    text: String,
    style: SpanStyle,
    linkStyle: TextLinkStyles,
    id: String,
    files: ((String, String) -> Unit)?
) {
    if (files == null) {
        append(text)
    } else {
        withLink(LinkAnnotation.Clickable("attachment", linkStyle) { files(id, text) }) {
            withStyle(style) { append(text) }
        }
    }
}

private val NOTE_SIZE = 0.75.em

/** A note body drawn natively from its Markdown. Lists, quotes, code and emphasis; raw HTML stays text. */
@Composable
fun MarkdownView(body: String, modifier: Modifier = Modifier, checklist: Checklist? = null) {
    MarkdownBlocks(body, modifier.fillMaxWidth().padding(horizontal = Spacing.lg), checklist)
}

/** The blocks of [body] without a page's width and padding, for a body inside a card or a chat bubble. */
@Composable
fun MarkdownBlocks(body: String, modifier: Modifier = Modifier, checklist: Checklist? = null) {
    val blocks = remember(body) { Markdown.blocks(body) }
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        blocks.forEach { block -> BlockView(block, checklist) }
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
            style = headingStyle(block.level, AppTheme.type)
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
        is MarkdownBlock.Code -> CodeBlock(block.text)
        MarkdownBlock.Rule -> Box(Modifier.fillMaxWidth().height(Sizes.hairline).background(colors.line))
        is MarkdownBlock.Table -> TableView(block)
        is MarkdownBlock.Image -> NoteImage(block)
        is MarkdownBlock.Footnotes -> FootnotesView(block)
    }
}

/** A picture on its own line, loaded through the server; if it cannot be had, its name is a link instead. */
@Composable
private fun NoteImage(block: MarkdownBlock.Image) {
    val loader = LocalNoteImages.current
    var state by remember { mutableStateOf<NoteImageState>(NoteImageState.Loading) }
    LaunchedEffect(block.url, loader) {
        val bitmap = loader?.load(block.url)
        state = if (bitmap != null) NoteImageState.Ready(bitmap) else NoteImageState.Missing
    }
    val shown = state
    val colors = AppTheme.colors
    when (shown) {
        is NoteImageState.Ready -> Image(
            bitmap = shown.bitmap.asImageBitmap(),
            contentDescription = block.alt.ifBlank { null },
            modifier = Modifier.fillMaxWidth().clip(Radii.control).border(Sizes.hairline, colors.line, Radii.control),
            contentScale = ContentScale.FillWidth
        )
        NoteImageState.Loading -> Box(
            Modifier.fillMaxWidth().height(Sizes.imagePlaceholder).clip(Radii.control).background(colors.selected)
        )
        NoteImageState.Missing -> AppRichText(
            inline("[${block.alt.ifBlank { block.url }}](${block.url})"),
            style = AppTheme.type.reading
        )
    }
}

private sealed interface NoteImageState {
    data object Loading : NoteImageState

    data object Missing : NoteImageState

    data class Ready(val bitmap: Bitmap) : NoteImageState
}

/** A grid that scrolls sideways; one line per cell keeps the rows aligned, long cells end with an ellipsis. */
@Composable
private fun TableView(table: MarkdownBlock.Table) {
    val colors = AppTheme.colors
    Row(
        Modifier.fillMaxWidth().clip(Radii.control).border(Sizes.hairline, colors.line, Radii.control)
            .horizontalScroll(rememberScrollState())
    ) {
        table.header.indices.forEach { column ->
            Column(Modifier.width(IntrinsicSize.Max)) {
                TableCell(table.header[column], header = true)
                table.rows.forEach { row -> TableCell(row[column], header = false) }
            }
        }
    }
}

@Composable
private fun TableCell(text: String, header: Boolean) {
    val colors = AppTheme.colors
    AppRichText(
        inline(text),
        modifier = Modifier.fillMaxWidth().widthIn(max = Sizes.tableCellMax)
            .background(if (header) colors.selected else Color.Transparent)
            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
        style = if (header) AppTheme.type.bodyStrong else AppTheme.type.reading,
        maxLines = 1
    )
}

/** Footnotes under a rule at the end of the body, numbered by their own labels. */
@Composable
private fun FootnotesView(block: MarkdownBlock.Footnotes) {
    val colors = AppTheme.colors
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        Box(Modifier.fillMaxWidth().height(Sizes.hairline).background(colors.line))
        block.notes.forEach { note ->
            Row {
                AppText(
                    note.id,
                    modifier = Modifier.width(Spacing.xl),
                    style = AppTheme.type.secondary,
                    color = colors.ink3
                )
                AppRichText(inline(note.text), style = AppTheme.type.secondary, color = colors.ink2)
            }
        }
    }
}
