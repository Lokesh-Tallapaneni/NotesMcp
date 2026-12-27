package app.notesmcp.android.core.accounts

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class AccountListTest {
    private val three = AccountList(listOf(SavedAccount("a"), SavedAccount("b"), SavedAccount("c")), openId = "b")

    @Test
    fun `a phone that kept no list has its first account`() {
        assertEquals(AccountList(listOf(SavedAccount("main"))), AccountList.decode(null, "main"))
        assertEquals("main", AccountList.decode("{ broken", "main").openId)
        assertEquals("main", AccountList.decode("""{"accounts":[]}""", "main").openId)
    }

    @Test
    fun `what was saved reads back`() {
        val list = three.changing("c") { it.copy(name = "Work", muted = true) }.copy(adding = "d")
        assertEquals(list, AccountList.decode(list.encode(), "main"))
    }

    @Test
    fun `an open account that is not listed falls back to the first`() {
        assertEquals("a", AccountList.decode(three.copy(openId = "gone").encode(), "main").openId)
    }

    @Test
    fun `an added account joins last and opens`() {
        val list = three.startAdding("d").added()
        assertEquals(listOf("a", "b", "c", "d"), list.accounts.map { it.id })
        assertEquals("d" to null, list.openId to list.adding)
        assertEquals(three, three.startAdding("d").stopAdding())
    }

    @Test
    fun `an added account takes a colour no other has and the others keep theirs`() {
        val two = AccountList(listOf(SavedAccount("a"))).startAdding("b").added()
        val three = two.startAdding("c").added()
        assertEquals(listOf(1, 2, 3), three.accounts.map { it.colour })
        val again = three.without("b").startAdding("d").added()
        assertEquals(mapOf("a" to 1, "c" to 3, "d" to 2), again.accounts.associate { it.id to it.colour })
    }

    @Test
    fun `no more than five`() {
        val full = AccountList((1..AccountList.MAX_ACCOUNTS).map { SavedAccount("$it") })
        assertFalse(full.canAdd)
        assertEquals(full, full.startAdding("6"))
    }

    @Test
    fun `removing the open account opens its neighbour and the last one stays`() {
        assertEquals("a", three.without("b").openId)
        assertEquals("b", three.opening("a").without("a").openId)
        assertEquals("b", three.without("c").openId)
        val one = AccountList(listOf(SavedAccount("a")))
        assertEquals(one, one.without("a"))
        assertEquals(three, three.without("nobody"))
    }

    @Test
    fun `the last account left is not muted, as only several can be`() {
        val two = AccountList(listOf(SavedAccount("a"), SavedAccount("b", name = "Work", muted = true)), openId = "a")
        assertEquals(listOf(SavedAccount("b", name = "Work")), two.without("a").accounts)
    }

    @Test
    fun `one of several left keeps its mute`() {
        val list = three.changing("c") { it.copy(muted = true) }.without("a")
        assertEquals(listOf(false, true), list.accounts.map { it.muted })
    }

    @Test
    fun `signing out of the only account forgets its name and mute`() {
        val one = AccountList(listOf(SavedAccount("a", name = "Work", muted = true, colour = 3)))
        assertEquals(listOf(SavedAccount("a", colour = 3)), one.without("a").accounts)
    }

    @Test
    fun `opening an account that is not there changes nothing`() {
        assertEquals(three, three.opening("nobody"))
    }
}
