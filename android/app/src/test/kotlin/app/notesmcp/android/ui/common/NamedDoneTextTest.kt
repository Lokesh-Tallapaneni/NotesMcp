package app.notesmcp.android.ui.common

import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.ItemAction
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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
    fun `an edit on the open item keeps its short wording`() {
        assertNull(ItemAction.ClearDue.namedDoneRes())
    }
}
