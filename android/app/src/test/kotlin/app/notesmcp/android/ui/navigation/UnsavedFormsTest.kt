package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.saveable.SaverScope
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** A tab, Menu, another row or a link asks before it drops a record form with typed values. */
class UnsavedFormsTest {
    private val type = DetailRoute.RecordType("p1", "Job")
    private val form = DetailRoute.RecordForm("p1", "Job", "r1")
    private val toTasks = PageMove(emptyList(), destination = Destination.TASKS)
    private val made = mutableListOf<PageMove>()

    private fun typedIn(route: DetailRoute) = UnsavedForms().apply { mark(route, true) }

    @Test
    fun `a tab that would drop typed values waits for the answer`() {
        val forms = typedIn(form)
        forms.leave(listOf(form), toTasks, made::add)
        assertEquals(emptyList<PageMove>(), made)
        assertNotNull(forms.waiting)
    }

    @Test
    fun `discarding makes the move and staying drops it`() {
        val forms = typedIn(form)
        forms.leave(listOf(form), toTasks, made::add)
        forms.stay()
        assertNull(forms.waiting)
        assertEquals(emptyList<PageMove>(), made)
        val toNotes = PageMove(emptyList(), destination = Destination.NOTES)
        forms.leave(listOf(form), toNotes, made::add)
        forms.discard(made::add)
        assertNull(forms.waiting)
        assertEquals(listOf(toNotes), made)
    }

    @Test
    fun `another row opened beside the list asks for the form it replaces`() {
        val forms = typedIn(form)
        forms.leave(listOf(type, form), PageMove(listOf(type, DetailRoute.Record("r2"))), made::add)
        assertEquals(emptyList<PageMove>(), made)
    }

    @Test
    fun `a form under another page is asked about too`() {
        val forms = typedIn(form)
        forms.leave(listOf(form, DetailRoute.Project("p1")), toTasks, made::add)
        assertEquals(emptyList<PageMove>(), made)
    }

    @Test
    fun `a move that keeps the form open does not ask`() {
        val forms = typedIn(form)
        val over = PageMove(listOf(form, DetailRoute.Record("r2")))
        forms.leave(listOf(form), over, made::add)
        assertEquals(listOf(over), made)
    }

    @Test
    fun `an untouched form is left without a question`() {
        val forms = typedIn(form)
        forms.mark(form, false)
        forms.leave(listOf(form), toTasks, made::add)
        assertEquals(listOf(toTasks), made)
    }

    @Test
    fun `the question and the move it is about survive the app being restored`() {
        val asked = PageMove(
            listOf(DetailRoute.Item("i1")),
            destination = Destination.TODAY,
            opened = "",
            text = "#home"
        )
        val forms = typedIn(form)
        forms.leave(listOf(form), asked, made::add)
        val saved = with(UnsavedForms.Saver) { SaverScope { true }.save(forms) }
        val restored = requireNotNull(UnsavedForms.Saver.restore(requireNotNull(saved)))
        assertEquals(asked, restored.waiting)
        restored.discard(made::add)
        assertEquals(listOf(asked), made)
        // The form is still marked, so staying after another restore keeps protecting it.
        restored.leave(listOf(form), toTasks, made::add)
        assertEquals(toTasks, restored.waiting)
    }
}
