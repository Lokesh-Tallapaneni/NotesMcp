package app.notesmcp.android.ui.common

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class OpenedListTest {
    @Test
    fun `a row's place names its neighbours and the list's length`() {
        val list = OpenedList.of(listOf("a", "b", "c"))
        assertEquals(ListPosition(1, 3, null, "b"), list.around("a"))
        assertEquals(ListPosition(2, 3, "a", "c"), list.around("b"))
        assertEquals(ListPosition(3, 3, "b", null), list.around("c"))
    }

    @Test
    fun `a page not in the list has no place in it`() {
        assertNull(OpenedList.of(listOf("a")).around("z"))
        assertNull(OpenedList.decode("").around("a"))
    }

    @Test
    fun `the list reads back after the process is recreated, repeats dropped and capped like the web`() {
        val ids = List(2100) { "r$it" } + "r0"
        val list = OpenedList.of(ids)
        assertEquals(2000, list.ids.size)
        assertEquals(list, OpenedList.decode(list.encode()))
        assertNull(list.around("r2000"))
    }
}
