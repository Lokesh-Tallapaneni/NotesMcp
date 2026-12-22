package app.notesmcp.android.ui.feature.projects

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.edit.CatalogAction
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** A project page closes only for its own archive, never for a toast about another project still showing. */
class ProjectNoticeTest {
    @Test
    fun `this project archived closes the page, restored reads it again`() {
        val archived = CatalogNotice.Done(3, CatalogAction.ArchiveProject("p1", "Ledger"))
        val restored = CatalogNotice.Done(4, CatalogAction.UnarchiveProject("p1", "Ledger"))
        assertEquals(ProjectNoticeEffect.CLOSE, projectNoticeHere(archived, "p1", seenOnArrival = null))
        assertEquals(ProjectNoticeEffect.REFRESH, projectNoticeHere(restored, "p1", seenOnArrival = null))
    }

    @Test
    fun `another project's archive still showing when the page opens does not close it`() {
        val earlier = CatalogNotice.Done(3, CatalogAction.ArchiveProject("pA", "Payments"))
        assertNull(projectNoticeHere(earlier, "pB", seenOnArrival = 3))
        assertNull(projectNoticeHere(earlier, "pB", seenOnArrival = null))
    }

    @Test
    fun `a notice older than the page or a failure does nothing`() {
        assertNull(
            projectNoticeHere(CatalogNotice.Done(3, CatalogAction.ArchiveProject("p1")), "p1", seenOnArrival = 3)
        )
        assertNull(projectNoticeHere(CatalogNotice.Failed(5, AppError.Unknown(IllegalStateException())), "p1", null))
        assertNull(projectNoticeHere(null, "p1", null))
    }
}
