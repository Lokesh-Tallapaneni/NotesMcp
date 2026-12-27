package app.notesmcp.android.domain

import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
import app.notesmcp.android.domain.format.MarkdownSpan
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.note.NoteGroup
import app.notesmcp.android.domain.note.NoteGroups
import app.notesmcp.android.domain.task.GraphViews
import app.notesmcp.android.domain.task.UpcomingGroups
import app.notesmcp.android.task
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ReadLogicTest {
    private val today = LocalDate.of(2026, 11, 13)

    private fun note(id: String, title: String = id, updatedAt: String, preview: String = "") =
        NoteSummary(id, title, preview, updatedAt, "local", false, false, false)

    // ---- Notes
    @Test
    fun `checkbox lines become task blocks that remember their body line`() {
        val body = listOf(
            "# Plan",
            "",
            "- [x] Draw the flow",
            "- [ ] Review with finance",
            "  - [X] nested done",
            "- plain bullet",
            "",
            "```",
            "- [ ] in code",
            "```",
            "- [ ] last"
        ).joinToString("\n")
        val tasks = Markdown.blocks(body).filterIsInstance<MarkdownBlock.Task>()
        assertEquals(
            listOf(
                MarkdownBlock.Task("Draw the flow", true, 0, 2),
                MarkdownBlock.Task("Review with finance", false, 0, 3),
                MarkdownBlock.Task("nested done", true, 1, 4),
                MarkdownBlock.Task("last", false, 0, 10)
            ),
            tasks
        )
    }

    @Test
    fun `a checkbox line is previewed as its text and a plain bullet is still a bullet`() {
        assertEquals("Draw the flow", Markdown.preview("- [ ] Draw the flow", 40))
        assertEquals(MarkdownBlock.Bullet("plain", 0), Markdown.blocks("- plain").single())
    }

    @Test
    fun `pinned notes come first whatever their age`() {
        val today = LocalDate.of(2026, 11, 14)
        val old = note("old", "Old", "2026-01-01T09:00:00+00:00").copy(pinned = true)
        val fresh = note("new", "New", "2026-11-14T09:00:00+00:00")
        val groups = NoteGroups.group(listOf(fresh, old), today)
        assertEquals(listOf(NoteGroup.PINNED, NoteGroup.TODAY), groups.map { it.first })
        assertEquals(listOf("old"), groups.first().second.map { it.id })
    }

    @Test
    fun `the most recently pinned note is first in the pinned group`() {
        val today = LocalDate.of(2026, 11, 14)
        val earlier = note("a", "A", "2026-11-14T09:00:00+00:00")
            .copy(pinned = true, pinnedAt = "2026-11-10T08:00:00+00:00")
        val later = note("b", "B", "2026-01-01T09:00:00+00:00")
            .copy(pinned = true, pinnedAt = "2026-11-12T08:00:00+00:00")
        val groups = NoteGroups.group(listOf(earlier, later), today)
        assertEquals(listOf("b", "a"), groups.first().second.map { it.id })
    }

    @Test
    fun `notes group by how recently they changed`() {
        val notes = listOf(
            note("a", updatedAt = "2026-11-13T09:00:00+00:00"),
            note("b", updatedAt = "2026-11-10T09:00:00+00:00"),
            note("c", updatedAt = "2026-10-01T09:00:00+00:00")
        )
        val groups = NoteGroups.group(notes, today)
        assertEquals(listOf(NoteGroup.TODAY, NoteGroup.THIS_WEEK, NoteGroup.EARLIER), groups.map { it.first })
        assertEquals(listOf("a"), groups[0].second.map { it.id })
    }

    @Test
    fun `empty groups are left out and unreadable times go to earlier`() {
        val groups = NoteGroups.group(listOf(note("x", updatedAt = "garbage")), today)
        assertEquals(listOf(NoteGroup.EARLIER), groups.map { it.first })
        assertTrue(NoteGroups.group(emptyList(), today).isEmpty())
    }

    @Test
    fun `seven days ago is earlier and six is this week`() {
        val six = note("six", updatedAt = "2026-11-07T00:00:00+00:00")
        val seven = note("seven", updatedAt = "2026-11-06T00:00:00+00:00")
        val groups = NoteGroups.group(listOf(six, seven), today).toMap()
        assertEquals(listOf("six"), groups[NoteGroup.THIS_WEEK]?.map { it.id })
        assertEquals(listOf("seven"), groups[NoteGroup.EARLIER]?.map { it.id })
    }

    @Test
    fun `note filter needs every word in the title or first line`() {
        val notes = listOf(
            note("a", "Payments architecture", "2026-11-13T00:00:00+00:00", "ledger design"),
            note("b", "Reading list", "2026-11-13T00:00:00+00:00", "Compose")
        )
        assertEquals(listOf("a"), NoteGroups.filter(notes, "payments LEDGER").map { it.id })
        assertTrue(NoteGroups.filter(notes, "zzz").isEmpty())
        assertEquals(2, NoteGroups.filter(notes, "  ").size)
    }

    // ---- Upcoming
    @Test
    fun `upcoming splits overdue days and later and drops done or undated`() {
        val tasks = listOf(
            task("over", status = TaskStatus.OVERDUE, dueAt = "2026-11-08T17:00:00+00:00"),
            task("today", dueAt = "2026-11-13T17:00:00+00:00"),
            task("soon", dueAt = "2026-11-15T17:00:00+00:00"),
            task("soon2", dueAt = "2026-11-15T09:00:00+00:00"),
            task("far", dueAt = "2027-01-01T09:00:00+00:00"),
            task("done", dueAt = "2026-11-14T09:00:00+00:00", done = true),
            task("none"),
            task("bad", dueAt = "someday")
        )
        val upcoming = UpcomingGroups.group(tasks, today)
        assertEquals(listOf("over"), upcoming.overdue.map { it.id })
        assertEquals(listOf(LocalDate.of(2026, 11, 13), LocalDate.of(2026, 11, 15)), upcoming.days.map { it.first })
        assertEquals(listOf("soon", "soon2"), upcoming.days[1].second.map { it.id })
        assertEquals(listOf("far"), upcoming.later.map { it.id })
        assertTrue(UpcomingGroups.group(emptyList(), today).isEmpty)
    }

    @Test
    fun `a task due before today counts as overdue even if the server said open`() {
        val upcoming = UpcomingGroups.group(listOf(task("late", dueAt = "2026-11-01T09:00:00+00:00")), today)
        assertEquals(listOf("late"), upcoming.overdue.map { it.id })
    }

    @Test
    fun `upcoming reads a due time in the servers zone, so near midnight it agrees with the server`() {
        val india = java.time.ZoneId.of("Asia/Kolkata")
        // 20:00 on the 12th in New York is 06:30 on the 13th in India, which is today there.
        val tasks = listOf(task("edge", dueAt = "2026-11-12T20:00:00-05:00"))
        assertEquals(listOf("edge"), UpcomingGroups.group(tasks, today.minusDays(0), null).overdue.map { it.id })
        val inIndia = UpcomingGroups.group(tasks, today, india)
        assertTrue(inIndia.overdue.isEmpty())
        assertEquals(listOf(today), inIndia.days.map { it.first })
    }

    @Test
    fun `upcoming comes from the servers dated tasks however many undated tasks the saved list holds`() {
        val server = listOf(
            task("late", dueAt = "2026-11-01T09:00:00+00:00"),
            task("soon", dueAt = "2026-11-14T09:00:00Z")
        )
        val savedFirstPage = (1..3).map { task("undated$it") }
        val upcoming = UpcomingGroups.group(UpcomingGroups.withLocal(server, savedFirstPage), today)
        assertEquals(listOf("late"), upcoming.overdue.map { it.id })
        assertEquals(listOf("soon"), upcoming.days.flatMap { it.second }.map { it.id })
    }

    @Test
    fun `a task changed on the phone shows its local state in upcoming before the server hears of it`() {
        val server = listOf(
            task("paid", dueAt = "2026-11-14T09:00:00Z"),
            task("moved", dueAt = "2026-11-14T09:00:00Z")
        )
        val saved = listOf(
            task("paid", dueAt = "2026-11-14T09:00:00Z", done = true, pending = true),
            task("moved", dueAt = "2026-11-20T09:00:00Z", pending = true),
            task("added offline", dueAt = "2026-11-15T09:00:00Z", pending = true),
            task("added offline, no date", pending = true)
        )
        val upcoming = UpcomingGroups.group(UpcomingGroups.withLocal(server, saved), today)
        assertEquals(
            listOf("added offline", "moved"),
            upcoming.days.flatMap { it.second }.map { it.id }
        )
    }

    @Test
    fun `more overdue tasks than one page are marked so the header can say so`() {
        val late = listOf(task("late", dueAt = "2026-11-01T09:00:00Z"))
        val upcoming = UpcomingGroups.group(late, today, overdueMore = true)
        assertTrue(upcoming.overdueMore)
        assertTrue(!UpcomingGroups.group(emptyList(), today).overdueMore)
    }

    // ---- Markdown
    @Test
    fun `markdown blocks`() {
        val blocks = Markdown.blocks(
            "# Title\n\nFirst line\nsecond line\n\n- one\n  - nested\n1. step\n> quoted\n---\n```\ncode here\n```"
        )
        assertEquals(MarkdownBlock.Heading(1, "Title"), blocks[0])
        assertEquals(MarkdownBlock.Paragraph("First line second line"), blocks[1])
        assertEquals(MarkdownBlock.Bullet("one", 0), blocks[2])
        assertEquals(MarkdownBlock.Bullet("nested", 1), blocks[3])
        assertEquals(MarkdownBlock.Numbered(1, "step"), blocks[4])
        assertEquals(MarkdownBlock.Quote("quoted"), blocks[5])
        assertEquals(MarkdownBlock.Rule, blocks[6])
        assertEquals(MarkdownBlock.Code("code here"), blocks[7])
    }

    @Test
    fun `an unclosed code fence still shows its text and empty input has no blocks`() {
        assertEquals(listOf(MarkdownBlock.Code("a\nb")), Markdown.blocks("```\na\nb"))
        assertTrue(Markdown.blocks("").isEmpty())
        assertTrue(Markdown.blocks("\n\n  \n").isEmpty())
    }

    @Test
    fun `html is shown as text and a hash without a space is not a heading`() {
        assertEquals(listOf(MarkdownBlock.Paragraph("<b>x</b> #tag")), Markdown.blocks("<b>x</b> #tag"))
        assertEquals(listOf(MarkdownBlock.Paragraph("#tag")), Markdown.blocks("#tag"))
    }

    @Test
    fun `inline spans`() {
        val spans = Markdown.spans("a **b** `c` [d](http://x) *e* _f_ g")
        assertEquals(MarkdownSpan("b", bold = true), spans[1])
        assertEquals(MarkdownSpan("c", code = true), spans[3])
        assertEquals(MarkdownSpan("d", link = "http://x"), spans[5])
        assertEquals(MarkdownSpan("e", italic = true), spans[7])
        assertEquals(MarkdownSpan("f", italic = true), spans[9])
        assertEquals(MarkdownSpan(" g"), spans.last())
    }

    @Test
    fun `unmatched markers stay as plain text`() {
        assertEquals(listOf(MarkdownSpan("2 ** 3 and a_b")), Markdown.spans("2 ** 3 and a_b"))
        assertTrue(Markdown.spans("").isEmpty())
    }

    @Test
    fun `preview is the first line as plain text`() {
        assertEquals("Before launch", Markdown.preview("## Before launch\n- a", 140))
        assertEquals("Compose performance", Markdown.preview("- Compose performance\n- Room", 140))
        assertEquals("bold and code", Markdown.preview("**bold** and `code`", 140))
        assertEquals("Link text", Markdown.preview("[Link text](http://x)", 140))
        assertEquals("quoted", Markdown.preview("> quoted", 140))
        assertEquals("1 step", Markdown.preview("1 step", 140))
    }

    @Test
    fun `preview skips blank lines and code fences and respects the length`() {
        assertEquals("second", Markdown.preview("\n\n  second", 140))
        assertEquals("", Markdown.preview("", 140))
        assertEquals("", Markdown.preview("   \n  ", 140))
        assertEquals("abc", Markdown.preview("abcdef", 3))
        assertEquals("code", Markdown.preview("```\ncode", 140))
    }

    @Test
    fun `a message of a picture is previewed as its description and marks alone as written`() {
        assertEquals("Graph", Markdown.messagePreview("![Graph](attachment:a1)\nMore", 140))
        assertEquals("More", Markdown.messagePreview("![](attachment:a1)\nMore", 140))
        assertEquals("---", Markdown.messagePreview("---", 140))
        assertEquals("Read this", Markdown.messagePreview("![](attachment:a1) Read this\nNext", 140))
        assertEquals("**literal**", Markdown.messagePreview("```\n**literal**\n```", 140))
        assertEquals("after", Markdown.messagePreview("```\n```\n**after**", 140))
        assertEquals("", Markdown.preview("![Graph](attachment:a1)", 140))
    }

    // ---- Graph
    private fun node(id: String, parent: String? = null) =
        GraphNode(id, id, TaskStatus.OPEN, parent, null, 0, 0, "local")

    @Test
    fun `tree puts children under parents with depth`() {
        val graph = Graph(listOf(node("child", "p"), node("p"), node("grand", "child"), node("solo")), emptyList())
        val rows = GraphViews.tree(graph).map { it.node.id to it.depth }
        assertEquals(listOf("p" to 0, "child" to 1, "grand" to 2, "solo" to 0), rows)
    }

    @Test
    fun `tree survives missing parents and cycles`() {
        val orphan = GraphViews.tree(Graph(listOf(node("a", "gone")), emptyList()))
        assertEquals(listOf("a" to 0), orphan.map { it.node.id to it.depth })
        val cycle = GraphViews.tree(Graph(listOf(node("a", "b"), node("b", "a")), emptyList()))
        assertEquals(setOf("a", "b"), cycle.map { it.node.id }.toSet())
        assertEquals(2, cycle.size)
    }

    @Test
    fun `blockers are grouped and sorted by how many wait`() {
        val graph = Graph(
            listOf(node("a"), node("b"), node("c"), node("d")),
            listOf("a" to "b", "c" to "b", "c" to "d", "ghost" to "a")
        )
        val groups = GraphViews.blockers(graph)
        assertEquals(listOf("c", "a"), groups.map { it.blocker.id })
        assertEquals(listOf("b", "d"), groups[0].blocked.map { it.id })
    }

    @Test
    fun `a body opening with its own title as a heading previews what follows, as the web's notes list does`() {
        val body = "# Payments architecture\n\n## Services\n\n- Ledger owns balances"
        assertEquals("Services", Markdown.preview(body, 140, title = "payments Architecture "))
        assertEquals("Payments architecture", Markdown.preview(body, 140, title = "Ledger"))
    }

    @Test
    fun `past a repeated title an image or a rule is skipped to the next text`() {
        val image = "# Plan\n\n![Diagram](attachment:abc)\n\nCall the bank"
        assertEquals("Call the bank", Markdown.preview(image, 140, title = "Plan"))
        assertEquals("Call the bank", Markdown.preview("# Plan\n---\nCall the bank", 140, title = "Plan"))
        assertEquals("", Markdown.preview("# Plan", 140, title = "Plan"))
    }
}
