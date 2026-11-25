package app.notesmcp.android.domain.format

/** A block of a note body as the reader draws it. */
sealed interface MarkdownBlock {
    data class Heading(val level: Int, val text: String) : MarkdownBlock

    data class Paragraph(val text: String) : MarkdownBlock

    data class Bullet(val text: String, val depth: Int) : MarkdownBlock

    /** A checkbox item; [line] is its 0-based line in the body, which is how the server is told to tick it. */
    data class Task(val text: String, val checked: Boolean, val depth: Int, val line: Int) : MarkdownBlock

    data class Numbered(val number: Int, val text: String) : MarkdownBlock

    data class Quote(val text: String) : MarkdownBlock

    data class Code(val text: String) : MarkdownBlock

    data object Rule : MarkdownBlock
}

/** A piece of text inside a block with its inline style. */
data class MarkdownSpan(
    val text: String,
    val bold: Boolean = false,
    val italic: Boolean = false,
    val code: Boolean = false,
    val link: String? = null
)

private val HEADING = Regex("^(#{1,6})\\s+(.*)$")
private val BULLET = Regex("^(\\s*)[-*+]\\s+(.*)$")
private val TASK = Regex("^(\\s*)[-*+]\\s+\\[([ xX])]\\s+(.*)$")
private val NUMBERED = Regex("^\\s*(\\d{1,9})[.)]\\s+(.*)$")
private val RULE = Regex("^\\s*([-*_])\\s*(\\1\\s*){2,}$")
private val INLINE = Regex(
    "(\\*\\*(.+?)\\*\\*)|(`([^`]+)`)|(\\[([^\\]]+)]\\(([^)\\s]+)\\))|(\\*([^*]+)\\*)|(_([^_]+)_)" +
        "|(<((?:https?://|mailto:|tel:)[^>\\s]+)>)" +
        "|(https?://[^\\s<>()]*[^\\s<>().,;:!?'\"])"
)
private val TITLE_LINK = Regex("!?\\[([^\\]]*)]\\([^)]*\\)")
private val TITLE_CHECKBOX = Regex("\\[[ xX]]\\s*")
private val TITLE_LINE_MARKER = Regex("^\\s*(?:#{1,6}\\s*|[-*+]\\s+|\\d+\\.\\s+|>\\s*)", RegexOption.MULTILINE)
private val TITLE_EMPHASIS = Regex("\\*\\*|__|~~|`")
private val TITLE_BRACKET = Regex("[\\[\\]]")
private val TITLE_SPACE = Regex("\\s+")
private const val INDENT_WIDTH = 2
private const val FENCE = "```"
private const val TILDE_FENCE = "~~~"
private const val CODE_INDENT = 4

private fun String.opensFence() = trimStart().let { it.startsWith(FENCE) || it.startsWith(TILDE_FENCE) }

private const val BOLD_GROUP = 2
private const val CODE_GROUP = 4
private const val LINK_TEXT_GROUP = 6
private const val LINK_URL_GROUP = 7
private const val STAR_ITALIC_GROUP = 9
private const val UNDERSCORE_ITALIC_GROUP = 11
private const val ANGLE_LINK_GROUP = 13
private const val BARE_URL_GROUP = 14

/** A small, safe Markdown reader: headings, lists, quotes, code and inline emphasis. Raw HTML is shown as text. */
object Markdown {
    fun blocks(body: String): List<MarkdownBlock> {
        val parser = BlockParser()
        body.lines().forEach(parser::feed)
        return parser.finish()
    }

    /** The first line of a body as plain text for a list row: no heading, bullet or emphasis markers. */
    fun preview(body: String, maxLength: Int): String {
        val line = body.lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() && !it.opensFence() }
            ?: return ""
        val text = when (val block = blocks(line).firstOrNull()) {
            is MarkdownBlock.Heading -> block.text
            is MarkdownBlock.Paragraph -> block.text
            is MarkdownBlock.Bullet -> block.text
            is MarkdownBlock.Task -> block.text
            is MarkdownBlock.Numbered -> block.text
            is MarkdownBlock.Quote -> block.text
            else -> ""
        }
        return spans(text).joinToString("") { it.text }.take(maxLength)
    }

    /**
     * A title as plain text for rows and screen readers: `[text](url)` keeps the text, and checkbox, heading, list,
     * bold, strike and code markers go. Same rules as the web's `NM.plainText`, so both surfaces read alike.
     */
    fun plainTitle(title: String): String = title
        .replace(TITLE_LINK, "$1")
        .replace(TITLE_CHECKBOX, "")
        .replace(TITLE_LINE_MARKER, "")
        .replace(TITLE_EMPHASIS, "")
        .replace(TITLE_BRACKET, "")
        .replace(TITLE_SPACE, " ")
        .trim()

    /** Splits [text] into styled spans. Unmatched markers stay as plain text. */
    fun spans(text: String): List<MarkdownSpan> {
        val spans = mutableListOf<MarkdownSpan>()
        var cursor = 0
        INLINE.findAll(text).forEach { match ->
            if (match.range.first > cursor) spans += MarkdownSpan(text.substring(cursor, match.range.first))
            spans += spanOf(match.groupValues)
            cursor = match.range.last + 1
        }
        if (cursor < text.length) spans += MarkdownSpan(text.substring(cursor))
        return spans
    }

    private fun spanOf(groups: List<String>): MarkdownSpan = when {
        groups[BOLD_GROUP].isNotEmpty() -> MarkdownSpan(groups[BOLD_GROUP], bold = true)
        groups[CODE_GROUP].isNotEmpty() -> MarkdownSpan(groups[CODE_GROUP], code = true)
        groups[LINK_TEXT_GROUP].isNotEmpty() -> MarkdownSpan(groups[LINK_TEXT_GROUP], link = groups[LINK_URL_GROUP])
        groups[STAR_ITALIC_GROUP].isNotEmpty() -> MarkdownSpan(groups[STAR_ITALIC_GROUP], italic = true)
        groups[UNDERSCORE_ITALIC_GROUP].isNotEmpty() -> MarkdownSpan(groups[UNDERSCORE_ITALIC_GROUP], italic = true)
        // <https://...>, <mailto:...>, <tel:...> and a bare web address are links to themselves.
        groups[ANGLE_LINK_GROUP].isNotEmpty() -> MarkdownSpan(groups[ANGLE_LINK_GROUP], link = groups[ANGLE_LINK_GROUP])
        else -> MarkdownSpan(groups[BARE_URL_GROUP], link = groups[BARE_URL_GROUP])
    }
}

/** Reads a body line by line, keeping the paragraph and code fence being built. */
private class BlockParser {
    private val blocks = mutableListOf<MarkdownBlock>()
    private val paragraph = mutableListOf<String>()
    private var code: MutableList<String>? = null
    private var lineNumber = -1

    fun feed(raw: String) {
        lineNumber++
        val open = code
        if (open != null) {
            if (raw.opensFence()) closeCode(open) else open += raw
        } else {
            feedText(raw.trimEnd())
        }
    }

    fun finish(): List<MarkdownBlock> {
        code?.let { closeCode(it) }
        flushParagraph()
        return blocks
    }

    private fun feedText(line: String) {
        when {
            line.opensFence() -> {
                flushParagraph()
                code = mutableListOf()
            }
            line.isBlank() -> flushParagraph()
            RULE.matches(line) -> addBlock(MarkdownBlock.Rule)
            else -> {
                val block = lineBlock(line)
                if (block != null) addBlock(block) else paragraph += line.trim()
            }
        }
    }

    private fun closeCode(lines: List<String>) {
        blocks += MarkdownBlock.Code(lines.joinToString("\n"))
        code = null
    }

    private fun addBlock(block: MarkdownBlock) {
        flushParagraph()
        blocks += block
    }

    private fun flushParagraph() {
        if (paragraph.isNotEmpty()) blocks += MarkdownBlock.Paragraph(paragraph.joinToString(" "))
        paragraph.clear()
    }

    /** Four spaces after a paragraph break, outside any list, is code: its checkbox-looking text is not a task. */
    private fun isIndentedCode(line: String): Boolean {
        val indent = line.takeWhile { it == ' ' || it == '	' }.sumOf { if (it == '	') CODE_INDENT else 1 }
        val last = blocks.lastOrNull()
        val inList = paragraph.isNotEmpty() ||
            last is MarkdownBlock.Task ||
            last is MarkdownBlock.Bullet ||
            last is MarkdownBlock.Numbered
        return indent >= CODE_INDENT && !inList
    }

    private fun lineBlock(line: String): MarkdownBlock? =
        HEADING.matchEntire(line)?.let { MarkdownBlock.Heading(it.groupValues[1].length, it.groupValues[2].trim()) }
            ?: TASK.matchEntire(line)?.takeUnless { isIndentedCode(line) }?.let {
                val (indent, mark, text) = it.destructured
                MarkdownBlock.Task(text.trim(), mark.isNotBlank(), indent.length / INDENT_WIDTH, lineNumber)
            }
            ?: BULLET.matchEntire(line)?.let {
                MarkdownBlock.Bullet(it.groupValues[2].trim(), it.groupValues[1].length / INDENT_WIDTH)
            }
            ?: NUMBERED.matchEntire(line)?.let {
                MarkdownBlock.Numbered(it.groupValues[1].toInt(), it.groupValues[2].trim())
            }
            ?: if (line.startsWith(">")) MarkdownBlock.Quote(line.removePrefix(">").trim()) else null
}
