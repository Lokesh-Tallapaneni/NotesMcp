package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.model.ProjectSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MoveTargetsTest {
    private fun projects(count: Int) = (1..count).map { ProjectSummary("p$it", "Project $it", archived = false) }

    @Test
    fun `every active project is offered, not just the first dozen`() {
        assertEquals(40, moveTargets(projects(40), null).size)
    }

    @Test
    fun `the project the item is already in is not offered`() {
        assertEquals(listOf("p1", "p3"), moveTargets(projects(3), "p2").map { it.id })
    }

    @Test
    fun `archived projects are not offered`() {
        val all = projects(2) + ProjectSummary("old", "Old", archived = true)
        assertEquals(listOf("p1", "p2"), moveTargets(all, null).map { it.id })
    }

    @Test
    fun `no projects means nothing to offer`() {
        assertTrue(moveTargets(emptyList(), "p1").isEmpty())
    }
}
