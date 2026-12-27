package app.notesmcp.android.ui.feature.projects

import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.task.TaskQuery
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Project and tag toasts name what they changed, in the web's words (toasts name the action and the item). */
class CatalogNamedNoticeTest {
    private fun named(action: CatalogAction) = action.namedDone()

    @Test
    fun `emptying the archive says how many items went, as the web does`() {
        assertEquals(2, CatalogAction.EmptyArchive(2).deletedCount())
        assertNull(CatalogAction.DeleteTag("ops").deletedCount())
        val xml = File("src/main/res/values/strings.xml").readText()
        assertTrue(xml.contains("<item quantity=\"other\">Deleted %1\$d items</item>"))
    }

    @Test
    fun `creating, renaming and archiving a project name it`() {
        assertEquals(R.string.notice_created_named to listOf("Ops"), named(CatalogAction.CreateProject("Ops")))
        val renamed = named(CatalogAction.RenameProject("p1", "Infra"))
        assertEquals(R.string.notice_renamed_named to listOf("Infra"), renamed)
        val archived = named(CatalogAction.ArchiveProject("p1", "Ops"))
        assertEquals(R.string.notice_archived_named to listOf("Ops"), archived)
    }

    @Test
    fun `setting and clearing a target name the project, as the web toast does`() {
        val set = named(CatalogAction.SetProjectTarget("p1", "Ops", "2027-01-31"))
        assertEquals(R.string.notice_target_set to listOf("Ops"), set)
        val cleared = named(CatalogAction.SetProjectTarget("p1", "Ops", null))
        assertEquals(R.string.notice_target_cleared to listOf("Ops"), cleared)
    }

    @Test
    fun `starring and unstarring name the project, as the web toast does`() {
        val on = named(CatalogAction.StarProject("p1", "Ops", starred = true))
        assertEquals(R.string.notice_starred_named to listOf("Ops"), on)
        val off = named(CatalogAction.StarProject("p1", "Ops", starred = false))
        assertEquals(R.string.notice_unstarred_named to listOf("Ops"), off)
    }

    @Test
    fun `held messages are named as the chat names them, and several are counted`() {
        val one = named(CatalogAction.SendHeld(listOf("m1"), "Reviewer", "please review"))
        assertEquals(R.string.agents_toast_sent to listOf("Reviewer", "please review"), one)
        val all = named(CatalogAction.SendHeld(listOf("m1", "m2", "m3"), "Reviewer", "please review"))
        assertEquals(R.string.agents_toast_sent_all to listOf("3"), all)
        val declined = named(CatalogAction.DeclineHeld("m1", "Builder", "Reviewer", "not now"))
        assertEquals(R.string.agents_toast_not_sent to listOf("Builder", "Reviewer"), declined)
    }

    @Test
    fun `tag changes name the tags`() {
        assertEquals(R.string.notice_created_tag to listOf("ops"), named(CatalogAction.CreateTag("ops")))
        assertEquals(R.string.notice_renamed_tag to listOf("a", "b"), named(CatalogAction.RenameTag("a", "b")))
        assertEquals(R.string.notice_merged_tag to listOf("a", "b"), named(CatalogAction.MergeTag("a", "b")))
        assertEquals(R.string.notice_deleted_tag to listOf("x"), named(CatalogAction.DeleteTag("x")))
    }

    @Test
    fun `a typed tag name is shown as the server stores it`() {
        val created = named(CatalogAction.CreateTag(" #Big Ideas "))
        assertEquals(R.string.notice_created_tag to listOf("big-ideas"), created)
        val renamed = named(CatalogAction.RenameTag("ops", "#Infra Team"))
        assertEquals(R.string.notice_renamed_tag to listOf("ops", "infra-team"), renamed)
        assertEquals(R.string.notice_merged_tag to listOf("a", "b"), named(CatalogAction.MergeTag("a", "#B")))
    }

    @Test
    fun `renaming a tag to the same name in capitals says it stays, as on the web`() {
        assertEquals(R.string.notice_tag_stays to listOf("ops"), named(CatalogAction.RenameTag("ops", "OPS")))
    }

    @Test
    fun `restoring a project and saving a view name them, as the web does`() {
        val restored = named(CatalogAction.UnarchiveProject("p1", "Ops"))
        assertEquals(R.string.notice_restored_named to listOf("Ops"), restored)
        val saved = named(CatalogAction.SaveView("Due this week", TaskQuery()))
        assertEquals(R.string.notice_saved_view_named to listOf("Due this week"), saved)
    }

    @Test
    fun `switching an agent rule names the rule and which way, in the web's words`() {
        val label = "Hold deletes for review"
        assertEquals(R.string.notice_rule_on to listOf(label), named(CatalogAction.SetRule("deletes", true, label)))
        assertEquals(R.string.notice_rule_off to listOf(label), named(CatalogAction.SetRule("deletes", false, label)))
    }

    @Test
    fun `an archive without a known name keeps the short label`() {
        assertNull(named(CatalogAction.ArchiveProject("p1")))
    }

    @Test
    fun `running an agent or resuming a pair names them, in the web's words`() {
        val start = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.START)
        assertEquals(R.string.notice_agent_started to listOf("Planner"), named(start))
        val stop = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.STOP)
        assertEquals(R.string.notice_agent_stopped to listOf("Planner"), named(stop))
        val restart = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.RESTART)
        assertEquals(R.string.notice_agent_restarted to listOf("Planner"), named(restart))
        val answer = CatalogAction.RunAgent("a1", "Planner", AgentMainAction.STOP_ANSWER)
        assertEquals(R.string.notice_answer_stopped to listOf("Planner"), named(answer))
    }

    @Test
    fun `a run that waits for its turn does not say it started`() {
        val done = CatalogNotice.Done(1, CatalogAction.StartRun("r1", "Login fails"))
        assertEquals(R.string.notice_agent_started to listOf("Login fails"), done.namedDone())
        assertEquals(R.string.notice_run_queued to listOf("Login fails"), done.copy(queued = true).namedDone())
    }
}
