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

    /** A picture on a line of its own: [url] is a web address or `attachment:<id>`; [alt] names it. */
    data class Image(val alt: String, val url: String) : MarkdownBlock

    /** A pipe table: the header row and the body rows, each padded or cut to the header's width. */
    data class Table(val header: List<String>, val rows: List<List<String>>) : MarkdownBlock

    /** Footnote definitions (`[^1]: text`), gathered at the end of the body in the order they were written. */
    data class Footnotes(val notes: List<Footnote>) : MarkdownBlock
}

/** One footnote: its label as written and its text. */
data class Footnote(val id: String, val text: String)

/** A piece of text inside a block with its inline style. */
data class MarkdownSpan(
    val text: String,
    val bold: Boolean = false,
    val italic: Boolean = false,
    val code: Boolean = false,
    val link: String? = null,
    /** A `[[wiki link]]`: the note title it names, resolved by the screen that draws it. */
    val wiki: String? = null,
    /** A footnote reference (`[^1]`): its label. */
    val note: String? = null,
    /** An `@[Name](person:id)` mention: the person's id; [text] is "@Name". */
    val mention: String? = null,
    /** An item quoted by its number (`#123`): the ref as written, opened by the screen that draws it. */
    val ref: String? = null
)

// #123 as a word of its own, as the server links it: not in a URL fragment, an entity or a longer word.
private const val REF_PATTERN = "(?<![\\w&#/])#(\\d{1,9})\\b"
private val REF = Regex(REF_PATTERN)
private val HEADING = Regex("^(#{1,6})\\s+(.*)$")
private val BULLET = Regex("^(\\s*)[-*+]\\s+(.*)$")
private val TASK = Regex("^(\\s*)[-*+]\\s+\\[([ xX])]\\s+(.*)$")
private val NUMBERED = Regex("^\\s*(\\d{1,9})[.)]\\s+(.*)$")
private val RULE = Regex("^\\s*([-*_])\\s*(\\1\\s*){2,}$")
private val INLINE = Regex(
    "(\\*\\*(.+?)\\*\\*)|(`([^`]+)`)|(\\[([^\\]]+)]\\(([^)\\s]+)\\))|(\\*([^*]+)\\*)|(_([^_]+)_)" +
        "|(<((?:https?://|mailto:|tel:)[^>\\s]+)>)" +
        "|(https?://[^\\s<>()]*[^\\s<>().,;:!?'\"])" +
        "|(\\[\\[([^\\]|\n]+)(?:\\|([^\\]\n]+))?]])" +
        "|(\\[\\^([^\\]\\s]+)])" +
        "|(!\\[([^\\]]*)]\\(([^)\\s]+)\\))" +
        "|(@\\[([^\\]\n]+)]\\(person:([^)\n]+)\\))" +
        "|($REF_PATTERN)"
)
private val IMAGE_LINE = Regex("^!\\[([^\\]]*)]\\(([^)\\s]+)\\)$")

/** A picture anywhere in a line; a linked picture (`[![a](u)](v)`) is left to the text, as a link. */
private val IMAGE_IN_TEXT = Regex("(?<!\\[)!\\[([^\\]]*)]\\(([^)\\s]+)\\)")
private val SPACES = Regex("\\s+")
private val FOOTNOTE_DEF = Regex("^\\[\\^([^\\]\\s]+)]:\\s*(.*)$")
private val TABLE_SEPARATOR = Regex("^\\s*\\|?\\s*:?-+:?\\s*(\\|\\s*:?-+:?\\s*)*\\|?\\s*$")
private val TITLE_WIKILINK = Regex("!?\\[\\[([^\\]|]+)(?:\\|([^\\]]+))?]]")
private val TITLE_LINK = Regex("!?\\[([^\\]]*)]\\([^)]*\\)")
private val TITLE_EMPHASIS = Regex("\\*\\*|__|~~|`")
private val TITLE_SPACE = Regex("\\s+")
private const val INDENT_WIDTH = 2
private const val CODE_INDENT = 4

private val FENCE_LINE = Regex("^ {0,3}(`{3,}|~{3,})(.*)$")

/** The fence a line opens (its run of backticks or tildes), or null. */
private fun String.fence(): String? = FENCE_LINE.matchEntire(this)?.groupValues?.get(1)

private fun String.opensFence() = fence() != null

/** CommonMark: the same character, at least as long, and nothing after it. */
private fun String.closesFence(opener: String): Boolean {
    val match = FENCE_LINE.matchEntire(this) ?: return false
    val run = match.groupValues[1]
    return run[0] == opener[0] && run.length >= opener.length && match.groupValues[2].isBlank()
}

private const val BOLD_GROUP = 2
private const val CODE_GROUP = 4
private const val LINK_TEXT_GROUP = 6
private const val LINK_URL_GROUP = 7
private const val STAR_ITALIC_GROUP = 9
private const val UNDERSCORE_ITALIC_GROUP = 11
private const val ANGLE_LINK_GROUP = 13
private const val BARE_URL_GROUP = 14
private const val WIKI_TARGET_GROUP = 16
private const val WIKI_LABEL_GROUP = 17
private const val NOTE_GROUP = 19
private const val IMAGE_ALT_GROUP = 21
private const val IMAGE_URL_GROUP = 22
private const val MENTION_NAME_GROUP = 24
private const val MENTION_ID_GROUP = 25
private const val REF_NUMBER_GROUP = 27

private fun String.isTableRow() = trimStart().startsWith("|")

private fun cellsOf(line: String): List<String> =
    line.trim().removePrefix("|").removeSuffix("|").split("|").map { it.trim() }

/** A small, safe Markdown reader: headings, lists, quotes, code and inline emphasis. Raw HTML is shown as text. */
object Markdown {
    fun blocks(body: String): List<MarkdownBlock> {
        val parser = BlockParser()
        body.lines().forEach(parser::feed)
        return parser.finish()
    }

    /**
     * The first line of a body with text, as plain text for a list row: no heading, bullet or emphasis markers. A
     * first line that is a heading repeating [title] is skipped, as the web's notes list does, so the row does not
     * say it twice; an image or rule after it is passed over too.
     */
    fun preview(body: String, maxLength: Int, title: String? = null): String =
        previewLines(body, title).map { lineText(it) }.firstOrNull { it.isNotBlank() }.orEmpty().take(maxLength)

    /** The same for a message, as the server's previews: a picture gives its description, marks alone themselves. */
    fun messagePreview(body: String, maxLength: Int): String {
        val words = messageLines(body).firstOrNull { it.isNotBlank() }
        val written = body.lineSequence().map { it.trim() }.firstOrNull { it.isNotEmpty() }
        return (words ?: written).orEmpty().take(maxLength)
    }

    /** Each line as plain words; a line of a code block as it is written. */
    private fun messageLines(body: String): Sequence<String> = sequence {
        var fence: String? = null
        for (line in body.lineSequence()) {
            val opener = fence
            when {
                opener == null -> {
                    fence = line.fence()
                    if (fence == null) yield(blocks(line).joinToString("") { textOf(it, pictures = true) }.trim())
                }
                line.closesFence(opener) -> fence = null
                else -> yield(line.trim())
            }
        }
    }

    private fun lineText(line: String): String = textOf(blocks(line).firstOrNull())

    private fun textOf(block: MarkdownBlock?, pictures: Boolean = false): String {
        val text = when (block) {
            is MarkdownBlock.Heading -> block.text
            is MarkdownBlock.Paragraph -> block.text
            is MarkdownBlock.Bullet -> block.text
            is MarkdownBlock.Task -> block.text
            is MarkdownBlock.Numbered -> block.text
            is MarkdownBlock.Quote -> block.text
            is MarkdownBlock.Image -> if (pictures) block.alt else ""
            else -> ""
        }
        return spans(text).joinToString("") { it.text }
    }

    /** The body's text lines, past a heading that only repeats [title]; an image or rule line reads as nothing. */
    private fun previewLines(body: String, title: String?): Sequence<String> {
        val lines = body.lineSequence().map { it.trim() }.filter { it.isNotEmpty() && !it.opensFence() }
        val first = lines.firstOrNull() ?: return emptySequence()
        val heading = (blocks(first).firstOrNull() as? MarkdownBlock.Heading)?.text?.trim()
        val repeatsTitle = title != null && heading.equals(title.trim(), ignoreCase = true)
        return if (repeatsTitle) lines.drop(1) else lines
    }

    /**
     * A title as plain text for rows and screen readers: `[[a|b]]` and `[text](url)` keep their text, and bold,
     * strike and code marks go. Brackets and a leading "#", "-" or "1." are part of a title ("[Ops] Deploy") and
     * stay. Same rules as the web's `NM.plainTitle`, so both surfaces read alike.
     */
    fun plainTitle(title: String): String = title
        .replace(TITLE_WIKILINK) { it.groupValues[2].ifEmpty { it.groupValues[1] } }
        .replace(TITLE_LINK, "$1")
        .replace(TITLE_EMPHASIS, "")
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

    private fun spanOf(groups: List<String>): List<MarkdownSpan> = when {
        groups[BOLD_GROUP].isNotEmpty() -> emphasis(MarkdownSpan(groups[BOLD_GROUP], bold = true))
        groups[STAR_ITALIC_GROUP].isNotEmpty() -> emphasis(MarkdownSpan(groups[STAR_ITALIC_GROUP], italic = true))
        groups[UNDERSCORE_ITALIC_GROUP].isNotEmpty() ->
            emphasis(MarkdownSpan(groups[UNDERSCORE_ITALIC_GROUP], italic = true))
        else -> listOf(plainSpanOf(groups))
    }

    /** Emphasised text, with each `#123` in it still an item ref in the same style. */
    private fun emphasis(span: MarkdownSpan): List<MarkdownSpan> {
        val text = span.text
        val parts = mutableListOf<MarkdownSpan>()
        var cursor = 0
        REF.findAll(text).forEach { match ->
            if (match.range.first > cursor) parts += span.copy(text = text.substring(cursor, match.range.first))
            parts += span.copy(text = match.value, ref = match.value)
            cursor = match.range.last + 1
        }
        if (cursor < text.length) parts += span.copy(text = text.substring(cursor))
        return parts
    }

    private fun plainSpanOf(groups: List<String>): MarkdownSpan = when {
        groups[CODE_GROUP].isNotEmpty() -> MarkdownSpan(groups[CODE_GROUP], code = true)
        groups[LINK_TEXT_GROUP].isNotEmpty() -> MarkdownSpan(groups[LINK_TEXT_GROUP], link = groups[LINK_URL_GROUP])
        // <https://...>, <mailto:...>, <tel:...> and a bare web address are links to themselves.
        groups[ANGLE_LINK_GROUP].isNotEmpty() -> MarkdownSpan(groups[ANGLE_LINK_GROUP], link = groups[ANGLE_LINK_GROUP])
        groups[BARE_URL_GROUP].isNotEmpty() -> MarkdownSpan(groups[BARE_URL_GROUP], link = groups[BARE_URL_GROUP])
        // [[Title]] and [[Title|shown text]] name a note by its title.
        groups[WIKI_TARGET_GROUP].isNotEmpty() -> {
            val (title, heading) = WikiLinks.parts(groups[WIKI_TARGET_GROUP])
            val named = if (heading == null) title else "$title \u203a $heading"
            MarkdownSpan(groups[WIKI_LABEL_GROUP].ifBlank { named }.trim(), wiki = title)
        }
        groups[NOTE_GROUP].isNotEmpty() -> MarkdownSpan(groups[NOTE_GROUP], note = groups[NOTE_GROUP])
        groups[MENTION_ID_GROUP].isNotEmpty() ->
            MarkdownSpan("@" + groups[MENTION_NAME_GROUP], mention = groups[MENTION_ID_GROUP])
        groups[REF_NUMBER_GROUP].isNotEmpty() ->
            MarkdownSpan("#" + groups[REF_NUMBER_GROUP], ref = "#" + groups[REF_NUMBER_GROUP])
        // A remote image is never fetched: it is a link named by its alt text (or its address).
        else -> MarkdownSpan(
            groups[IMAGE_ALT_GROUP].ifBlank {
                groups[IMAGE_URL_GROUP]
            },
            link = groups[IMAGE_URL_GROUP]
        )
    }
}

/** Reads a body line by line, keeping the paragraph and code fence being built. */
private class BlockParser {
    private val blocks = mutableListOf<MarkdownBlock>()
    private val paragraph = mutableListOf<String>()
    private val table = mutableListOf<String>()
    private val footnotes = mutableListOf<Footnote>()
    private var code: MutableList<String>? = null
    private var opener = ""
    private var lineNumber = -1

    fun feed(raw: String) {
        lineNumber++
        val open = code
        if (open != null) {
            if (raw.closesFence(opener)) closeCode(open) else open += raw
        } else {
            feedText(raw.trimEnd())
        }
    }

    fun finish(): List<MarkdownBlock> {
        code?.let { closeCode(it) }
        flushTable()
        flushParagraph()
        if (footnotes.isNotEmpty()) blocks += MarkdownBlock.Footnotes(footnotes.toList())
        return blocks
    }

    private fun feedText(line: String) {
        if (table.isNotEmpty() && !line.isTableRow()) flushTable()
        val footnote = FOOTNOTE_DEF.matchEntire(line)
        when {
            line.opensFence() -> {
                flushParagraph()
                opener = line.fence().orEmpty()
                code = mutableListOf()
            }
            line.isBlank() -> flushParagraph()
            line.isTableRow() -> {
                if (table.isEmpty()) flushParagraph()
                table += line
            }
            footnote != null -> footnotes += Footnote(footnote.groupValues[1], footnote.groupValues[2].trim())
            RULE.matches(line) -> addBlock(MarkdownBlock.Rule)
            else -> feedLine(line)
        }
    }

    private fun feedLine(line: String) {
        val block = lineBlock(line)
        when {
            block != null -> addWithPictures(block)
            IMAGE_IN_TEXT.containsMatchIn(line) -> splitAtPictures(line)
            else -> paragraph += line.trim()
        }
    }

    /** A picture inside a sentence is drawn as on the web: the text before it, the picture, then the rest. */
    private fun splitAtPictures(line: String) {
        var from = 0
        IMAGE_IN_TEXT.findAll(line).forEach { match ->
            line.substring(from, match.range.first).trim().takeIf { it.isNotEmpty() }?.let { paragraph += it }
            addBlock(MarkdownBlock.Image(match.groupValues[1].trim(), match.groupValues[2]))
            from = match.range.last + 1
        }
        line.substring(from).trim().takeIf { it.isNotEmpty() }?.let { paragraph += it }
    }

    /**
     * A list item, task, quote or heading cannot hold a block, so its pictures are drawn right after its text; the web
     * draws them inside the line. A picture inside a link stays a link.
     */
    private fun addWithPictures(block: MarkdownBlock) {
        val text = block.lineText()
        val pictures = text?.let { IMAGE_IN_TEXT.findAll(it).toList() }.orEmpty()
        if (text == null || pictures.isEmpty()) return addBlock(block)
        addBlock(block.withLineText(IMAGE_IN_TEXT.replace(text, " ").replace(SPACES, " ").trim()))
        pictures.forEach { addBlock(MarkdownBlock.Image(it.groupValues[1].trim(), it.groupValues[2])) }
    }

    private fun MarkdownBlock.lineText(): String? = when (this) {
        is MarkdownBlock.Heading -> text
        is MarkdownBlock.Bullet -> text
        is MarkdownBlock.Task -> text
        is MarkdownBlock.Numbered -> text
        is MarkdownBlock.Quote -> text
        else -> null
    }

    private fun MarkdownBlock.withLineText(value: String): MarkdownBlock = when (this) {
        is MarkdownBlock.Heading -> copy(text = value)
        is MarkdownBlock.Bullet -> copy(text = value)
        is MarkdownBlock.Task -> copy(text = value)
        is MarkdownBlock.Numbered -> copy(text = value)
        is MarkdownBlock.Quote -> copy(text = value)
        else -> this
    }

    private fun closeCode(lines: List<String>) {
        blocks += MarkdownBlock.Code(lines.joinToString("\n"))
        code = null
    }

    /** Pipe rows become a table only under a `|---|` separator; otherwise they were ordinary text. */
    private fun flushTable() {
        if (table.isEmpty()) return
        if (table.size >= 2 && TABLE_SEPARATOR.matches(table[1])) {
            val header = cellsOf(table[0])
            val rows = table.drop(2).map { row -> cellsOf(row).let { it + List(header.size) { "" } }.take(header.size) }
            blocks += MarkdownBlock.Table(header, rows)
        } else {
            table.forEach { paragraph += it.trim() }
        }
        table.clear()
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
        IMAGE_LINE.matchEntire(line)?.let { MarkdownBlock.Image(it.groupValues[1].trim(), it.groupValues[2]) }
            ?: textBlock(line)

    private fun textBlock(line: String): MarkdownBlock? =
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
