package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.ui.feature.projects.CatalogNotice
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** An open chat closes only once the server has archived it; a failed archive leaves it open beside the error. */
class ChatArchiveTest {
    private val archive = CatalogAction.ArchiveChat("c1", "Planner")

    @Test
    fun theChatClosesWhenItsArchiveIsDone() {
        assertTrue(archivedHere(CatalogNotice.Done(3, archive), "c1", seenOnArrival = null))
    }

    @Test
    fun aFailedOrRefusedArchiveKeepsTheChatOpen() {
        assertFalse(archivedHere(CatalogNotice.Failed(3, AppError.Unknown(IllegalStateException("boom"))), "c1", null))
        assertFalse(archivedHere(CatalogNotice.Unavailable(3, offline = true), "c1", null))
        assertFalse(archivedHere(CatalogNotice.NeedsAdmin(3), "c1", null))
        assertFalse(archivedHere(null, "c1", null))
    }

    @Test
    fun anotherChatsArchiveOrAnOlderNoticeDoesNotCloseThisOne() {
        assertFalse(archivedHere(CatalogNotice.Done(3, CatalogAction.ArchiveChat("c2", "Other")), "c1", null))
        assertFalse(archivedHere(CatalogNotice.Done(3, CatalogAction.ArchiveProject("p1")), "c1", null))
        // Reopening a chat restored from Undo must not close it again on the toast still showing.
        assertFalse(archivedHere(CatalogNotice.Done(3, archive), "c1", seenOnArrival = 3))
    }
}
