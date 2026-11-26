package app.notesmcp.android.domain.project

import app.notesmcp.android.domain.model.ProjectSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProjectTreeTest {
    private fun p(id: String, name: String, parent: String? = null) = ProjectSummary(id, name, false, parent)

    private val projects = listOf(
        p("pay", "Payments"),
        p("led", "Ledger", "pay"),
        p("ref", "Refunds", "led"),
        p("mob", "Mobile"),
        p("led2", "Ledger", "mob")
    )

    @Test
    fun `parents come before children, siblings by name, with depth and full path`() {
        val nodes = ProjectTree.ordered(projects)
        assertEquals(listOf("mob", "led2", "pay", "led", "ref"), nodes.map { it.project.id })
        assertEquals(listOf(0, 1, 0, 1, 2), nodes.map { it.depth })
        assertEquals("Payments / Ledger / Refunds", nodes.last().path)
    }

    @Test
    fun `same-named sub-projects are told apart by their path`() {
        assertEquals("Mobile / Ledger", ProjectTree.pathOf("led2", projects))
        assertEquals("Payments / Ledger", ProjectTree.pathOf("led", projects))
        assertNull(ProjectTree.pathOf("nope", projects))
    }

    @Test
    fun `a project whose parent is missing or loops is still listed once`() {
        val odd = listOf(p("a", "A", "gone"), p("b", "B", "c"), p("c", "C", "b"))
        val nodes = ProjectTree.ordered(odd)
        assertEquals(setOf("a", "b", "c"), nodes.map { it.project.id }.toSet())
        assertEquals(3, nodes.size)
    }

    @Test
    fun `the breadcrumb lists ancestors top first`() {
        assertEquals(listOf("Payments", "Ledger"), ProjectTree.ancestors("ref", projects).map { it.name })
        assertEquals(emptyList<ProjectSummary>(), ProjectTree.ancestors("pay", projects))
    }

    @Test
    fun `a project cannot be moved under itself or its descendants`() {
        val targets = ProjectTree.moveTargets("led", projects).map { it.project.id }
        assertEquals(listOf("mob", "led2", "pay"), targets)
    }

    @Test
    fun `search matches every word in the path and puts recent picks first`() {
        val nodes = ProjectTree.ordered(projects)
        assertEquals(listOf("led", "ref"), ProjectTree.search(nodes, "pay led", emptyList()).map { it.project.id })
        assertEquals(listOf("ref", "led"), ProjectTree.search(nodes, "pay led", listOf("ref")).map { it.project.id })
        assertEquals(5, ProjectTree.search(nodes, "", emptyList()).size)
    }

    @Test
    fun `a sibling with the same name blocks, in any case, but not itself, an archived one or another parent`() {
        val projects = listOf(
            ProjectSummary("a", "Payments", false),
            ProjectSummary("b", "Ledger", false, parentId = "a"),
            ProjectSummary("c", "Old", true, parentId = "a"),
            ProjectSummary("d", "Ledger", false)
        )
        assertEquals("b", ProjectTree.siblingNamed(" ledger ", "a", projects)?.id)
        assertEquals(null, ProjectTree.siblingNamed("Ledger", "a", projects, except = "b"))
        assertEquals(null, ProjectTree.siblingNamed("old", "a", projects))
        assertEquals("d", ProjectTree.siblingNamed("LEDGER", null, projects)?.id)
        assertEquals(null, ProjectTree.siblingNamed("Refunds", "a", projects))
    }
}
