package app.notesmcp.android.ui.common

import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The item page and the batch bar name the item the way the web does ("Completed: Call Sam"). */
class NamedDoneTextTest {
    @Test
    fun `state changes name the item`() {
        assertEquals(R.string.toast_completed, ItemAction.Complete().namedDoneRes())
        assertEquals(R.string.toast_reopened, ItemAction.Reopen.namedDoneRes())
        assertEquals(R.string.toast_unsnoozed, ItemAction.Unsnooze.namedDoneRes())
        assertEquals(R.string.toast_archived, ItemAction.Archive.namedDoneRes())
        assertEquals(R.string.toast_restored, ItemAction.Restore.namedDoneRes())
        assertEquals(R.string.toast_pinned, ItemAction.Pin.namedDoneRes())
        assertEquals(R.string.toast_unpinned, ItemAction.Unpin.namedDoneRes())
    }

    @Test
    fun `assigning names the person and the item, as the web does`() {
        assertEquals(R.string.toast_assigned, ItemAction.SetAssignee("Zed").namedDoneRes())
        assertEquals(R.string.toast_unassigned, ItemAction.SetAssignee(null).namedDoneRes())
        val xml = File("src/main/res/values/strings.xml").readText()
        assertTrue(xml.contains("<string name=\"toast_assigned\">Assigned to %1\$s: %2\$s</string>"))
        assertTrue(xml.contains("<string name=\"toast_unassigned\">Unassigned: %1\$s</string>"))
    }

    @Test
    fun `an edit on the open item keeps its short wording`() {
        assertNull(ItemAction.ClearDue.namedDoneRes())
    }

    @Test
    fun `saving a note or a title names the item, as the web does`() {
        assertEquals(R.string.toast_saved, ItemAction.EditBody("New body", null).namedDoneRes())
        assertEquals(R.string.toast_saved, ItemAction.EditTitleAndBody("Pay rent", "", null).namedDoneRes())
        assertEquals(R.string.toast_saved, ItemAction.Rename("Pay rent", null).namedDoneRes())
        val xml = File("src/main/res/values/strings.xml").readText()
        assertTrue(xml.contains("<string name=\"toast_saved\">Saved: %1\$s</string>"))
    }
}
