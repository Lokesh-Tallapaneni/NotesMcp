package app.notesmcp.android.domain.link

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class DeepLinkTest {
    @Test
    fun `an item link opens that item`() {
        val id = "01M7B2D7FGZD6YR7H1PBWKYCMW"
        assertEquals(DeepLink.Item(id), DeepLink.parse("notesmcp://item/$id"))
    }

    @Test
    fun `a reminder's link reads back as its item`() {
        assertEquals(DeepLink.Item("abc-1"), DeepLink.parse(DeepLink.itemUri("abc-1")))
    }

    @Test
    fun `a connect link fills in the address and key`() {
        val link =
            DeepLink.parse("notesmcp://connect?url=https%3A%2F%2Fnotes.example.com%3A8765&key=nmcp_abcd1234.s3cr-et")
        assertEquals(DeepLink.Connect("https://notes.example.com:8765", "nmcp_abcd1234.s3cr-et"), link)
    }

    @Test
    fun `a bare connect link just opens Connect`() {
        assertEquals(DeepLink.Connect(null, null), DeepLink.parse("notesmcp://connect"))
    }

    @Test
    fun `the key never shows up in the link's text`() {
        assertFalse(DeepLink.Connect("https://x", "nmcp_ab.secret").toString().contains("secret"))
    }

    @Test
    fun `anything else is refused`() {
        listOf(
            null,
            "",
            "https://item/abc",
            "notesmcp:item/abc",
            "notesmcp://items/abc",
            "notesmcp://item/",
            "notesmcp://item/a/b",
            "notesmcp://item/a%2Fb",
            "notesmcp://item/abc?x=1",
            "notesmcp://item/abc#top",
            "notesmcp://user@item/abc",
            "notesmcp://item:99/abc",
            "notesmcp://item/" + "a".repeat(200),
            "notesmcp://connect/extra",
            "notesmcp://connect?url=javascript:alert(1)",
            "notesmcp://connect?url=https://a&url=https://b",
            "notesmcp://connect?key=not-a-key",
            "notesmcp://connect?url=https://a&other=1",
            "notesmcp://connect?=x",
            "notesmcp://connect?url=%zz",
            "notesmcp://" + "x".repeat(5000)
        ).forEach { assertNull(it, DeepLink.parse(it)) }
    }

    @Test
    fun `go links open only the listed main screens`() {
        assertEquals(DeepLink.Go("today"), DeepLink.parse("notesmcp://go/today"))
        assertEquals(DeepLink.Go("inbox"), DeepLink.parse("notesmcp://go/inbox"))
        assertEquals(DeepLink.Go("search"), DeepLink.parse(DeepLink.goUri("search")))
        assertEquals(DeepLink.Go("projects"), DeepLink.parse("notesmcp://go/projects"))
        assertNull(DeepLink.parse("notesmcp://go/settings"))
        assertNull(DeepLink.parse("notesmcp://go/sources"))
        assertNull(DeepLink.parse("notesmcp://go/today?x=1"))
        assertNull(DeepLink.parse("notesmcp://go/"))
        assertNull(DeepLink.parse("notesmcp://go/today/extra"))
    }

    @Test
    fun aChatLinkOpensThatChat() {
        assertEquals(DeepLink.Chat("direct:0W2UFm9F"), DeepLink.parse(DeepLink.chatUri("direct:0W2UFm9F")))
        assertEquals(DeepLink.Run("01JG0RUN"), DeepLink.parse(DeepLink.runUri("01JG0RUN")))
        assertEquals(null, DeepLink.parse("notesmcp://chat/a b"))
        assertEquals(null, DeepLink.parse("notesmcp://chat/x?y=1"))
    }
}
