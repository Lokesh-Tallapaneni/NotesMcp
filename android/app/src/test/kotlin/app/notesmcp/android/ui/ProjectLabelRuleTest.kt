package app.notesmcp.android.ui

import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.project.ProjectTree
import com.lemonappdev.konsist.api.Konsist
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** CLAUDE.md 8a: projects are shown by full path in every picker. */
class ProjectLabelRuleTest {
    private val uiFiles = Konsist.scopeFromProduction().files
        .filter { it.packagee?.name?.startsWith("app.notesmcp.android.ui") == true }

    /** Calls that turn a picked project into an action; a screen making one must have picked it in the picker. */
    private val choices = listOf(
        "QuickAddEvent.ProjectChosen(",
        "ItemAction.MoveToProject(",
        "CatalogAction.MoveProject(",
        "CatalogAction.CreateProject("
    )

    @Test
    fun `the label helper writes the path from the top`() {
        assertEquals("Payments › Ledger › Refunds", ProjectTree.label(listOf("Payments", "Ledger", "Refunds")))
        val tree = listOf(
            ProjectSummary("p", "Payments", false),
            ProjectSummary("l", "Ledger", false, parentId = "p"),
            ProjectSummary("r", "Refunds", false, parentId = "l")
        )
        assertEquals("Payments › Ledger › Refunds", ProjectTree.pathOf("r", tree))
    }

    @Test
    fun `every screen that acts on a chosen project chooses it in ProjectPicker`() {
        val offenders = uiFiles.filter { file ->
            !file.name.endsWith("ViewModel") &&
                choices.any { file.text.contains(it) } &&
                !file.text.contains("ProjectPicker(")
        }
        assertTrue("choose projects with ProjectPicker (full paths): ${offenders.map { it.name }}", offenders.isEmpty())
    }

    @Test
    fun `the picker labels rows by full path, never by the bare name`() {
        val picker = uiFiles.single { it.name == "ProjectPicker" }.text
        assertTrue(picker.contains("node.path"))
        assertFalse(picker.contains("project.name"))
    }

    @Test
    fun `paths and breadcrumbs are joined only by the label helper`() {
        // Passing the separator to fold a long path for display is fine; building a path with it is not.
        val joins =
            Regex(
                listOf(
                    """joinToString\(\s*ProjectTree\.SEPARATOR""",
                    """\+\s*ProjectTree\.SEPARATOR""",
                    """ProjectTree\.SEPARATOR\s*\+"""
                ).joinToString("|")
            )
        val offenders = uiFiles.filter { joins.containsMatchIn(it.text) }
        assertTrue("use ProjectTree.label: ${offenders.map { it.name }}", offenders.isEmpty())
    }
}
