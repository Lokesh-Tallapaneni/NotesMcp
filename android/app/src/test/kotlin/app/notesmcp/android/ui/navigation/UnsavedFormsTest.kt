package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** A tab, Menu, another row or a link asks before it drops a record form with typed values. */
class UnsavedFormsTest {
    private val type = DetailRoute.RecordType("p1", "Job")
    private val form = DetailRoute.RecordForm("p1", "Job", "r1")
    private val moved = mutableListOf<String>()

    private fun typedIn(route: DetailRoute) = UnsavedForms().apply { mark(route, true) }

    @Test
    fun `a tab that would drop typed values waits for the answer`() {
        val forms = typedIn(form)
        forms.leave(listOf(form), emptyList()) { moved += "tasks" }
        assertEquals(emptyList<String>(), moved)
        assertNotNull(forms.waiting)
    }

    @Test
    fun `discarding makes the move and staying drops it`() {
        val forms = typedIn(form)
        forms.leave(listOf(form), emptyList()) { moved += "tasks" }
        forms.stay()
        assertNull(forms.waiting)
        assertEquals(emptyList<String>(), moved)
        forms.leave(listOf(form), emptyList()) { moved += "notes" }
        forms.discard()
        assertNull(forms.waiting)
        assertEquals(listOf("notes"), moved)
    }

    @Test
    fun `another row opened beside the list asks for the form it replaces`() {
        val forms = typedIn(form)
        forms.leave(listOf(type, form), listOf(type, DetailRoute.Record("r2"))) { moved += "r2" }
        assertEquals(emptyList<String>(), moved)
    }

    @Test
    fun `a form under another page is asked about too`() {
        val forms = typedIn(form)
        forms.leave(listOf(form, DetailRoute.Project("p1")), emptyList()) { moved += "tasks" }
        assertEquals(emptyList<String>(), moved)
    }

    @Test
    fun `a move that keeps the form open does not ask`() {
        val forms = typedIn(form)
        forms.leave(listOf(form), listOf(form, DetailRoute.Record("r2"))) { moved += "r2" }
        assertEquals(listOf("r2"), moved)
    }

    @Test
    fun `an untouched form is left without a question`() {
        val forms = typedIn(form)
        forms.mark(form, false)
        forms.leave(listOf(form), emptyList()) { moved += "tasks" }
        assertEquals(listOf("tasks"), moved)
    }
}
