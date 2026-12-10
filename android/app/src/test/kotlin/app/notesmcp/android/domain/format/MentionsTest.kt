package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.Person
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class MentionsTest {
    private val ana = Person("u-1", "Ana Lima", "ana@example.com")
    private val sam = Person("u-2", "Sam Okafor")

    @Test
    fun `an at sign at the end starts a mention`() {
        assertEquals(MentionTrigger(5, "An"), Mentions.trailing("Ping @An"))
        assertEquals(MentionTrigger(0, ""), Mentions.trailing("@"))
    }

    @Test
    fun `a stored mention reads as at name, like the web`() {
        assertEquals("Ask @Ana Lima and @Sam", Mentions.names("Ask @[Ana Lima](person:u-1) and @[Sam](person:u-2)"))
        assertEquals("no mention [x](y)", Mentions.names("no mention [x](y)"))
    }

    @Test
    fun `an email address or a finished mention is not a trigger`() {
        assertNull(Mentions.trailing("mail ana@example"))
        assertNull(Mentions.trailing("@[Ana Lima](person:u-1)"))
        assertNull(Mentions.trailing("no at sign"))
    }

    @Test
    fun `picking a person writes the server's token`() {
        val text = "Ping @An"
        val out = Mentions.insert(text, Mentions.trailing(text)!!, ana)
        assertEquals("Ping @[Ana Lima](person:u-1) ", out)
    }

    @Test
    fun `matches read the name and the detail`() {
        assertEquals(listOf(ana), Mentions.matches(listOf(ana, sam), "example"))
        assertEquals(listOf(sam), Mentions.matches(listOf(ana, sam), "oka"))
        assertEquals(listOf(ana, sam), Mentions.matches(listOf(ana, sam), ""))
    }

    @Test
    fun `a name that would break the token is never offered`() {
        assertFalse(Mentions.canMention(Person("x", "Bad ] name")))
        assertFalse(Mentions.canMention(Person("a)b", "Name")))
        assertEquals(emptyList<Person>(), Mentions.matches(listOf(Person("a)b", "Name")), ""))
    }

    @Test
    fun `a mention token draws as at name`() {
        val spans = Markdown.spans("Ask @[Ana Lima](person:u-1) today")
        assertEquals(listOf("Ask ", "@Ana Lima", " today"), spans.map { it.text })
        assertEquals("u-1", spans[1].mention)
        assertNull(spans[1].link)
    }
}
