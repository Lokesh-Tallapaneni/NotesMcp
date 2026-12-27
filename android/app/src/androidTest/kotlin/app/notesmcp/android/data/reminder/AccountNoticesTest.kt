package app.notesmcp.android.data.reminder

import android.Manifest
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.rule.GrantPermissionRule
import app.notesmcp.android.di.AccountFiles
import app.notesmcp.android.domain.reminder.Reminder
import app.notesmcp.android.domain.reminder.RunNotice
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Two accounts' notifications stand beside each other, and signing out of one takes only its own away. */
@RunWith(AndroidJUnit4::class)
class AccountNoticesTest {
    @get:Rule
    val allowed: GrantPermissionRule = GrantPermissionRule.grant(Manifest.permission.POST_NOTIFICATIONS)

    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val manager = context.getSystemService(NotificationManager::class.java)

    @After
    fun clear() = manager.cancelAll()

    private fun shown(count: Int): List<String> {
        // Posting and cancelling reach the system a moment later.
        repeat(WAITS) {
            if (manager.activeNotifications.size == count) return tags()
            Thread.sleep(WAIT_MS)
        }
        return tags()
    }

    private fun tags() = manager.activeNotifications.map { it.tag }.sorted()

    @Test
    fun the_same_task_of_two_accounts_shows_twice_and_a_sign_out_clears_one() {
        val notifier = ReminderNotifier(context)
        val task = listOf(Reminder("k", "item1", "Pay rent"))
        assertTrue(notifier.show(NoticeFrom("a", "Home"), task))
        assertTrue(notifier.show(NoticeFrom("ab", "Work"), task))
        assertEquals(listOf("a/reminders", "ab/reminders"), shown(2))
        clearNotices(context, "a")
        assertEquals(listOf("ab/reminders"), shown(1))
    }

    @Test
    fun runs_already_told_of_only_correct_a_notice_that_is_showing() {
        val notifier = AgentRunNotifier(context)
        val two = RunNotice("r1", "Triage", "Bug", 2, listOf("run:r1", "run:r2"), fresh = true)
        notifier.show(NoticeFrom("a"), two, aloud = false)
        Thread.sleep(WAIT_MS * 4)
        assertEquals(emptyList<String>(), tags())
        notifier.show(NoticeFrom("a"), two, aloud = true)
        assertEquals(listOf("a/runs"), shown(1))
        notifier.show(NoticeFrom("a"), two.copy(waiting = 1), aloud = false)
        val said = { manager.activeNotifications.single().notification.extras.getString("android.title") }
        repeat(WAITS) { if (said() != "Triage waits for you") Thread.sleep(WAIT_MS) }
        assertEquals("Triage waits for you", said())
    }

    @Test
    fun an_intent_from_before_there_were_accounts_means_the_first() {
        assertEquals(AccountFiles.FIRST, Intent().accountId())
        assertEquals("ab", Intent().from(NoticeFrom("ab")).accountId())
    }

    private companion object {
        const val WAITS = 40
        const val WAIT_MS = 50L
    }
}
