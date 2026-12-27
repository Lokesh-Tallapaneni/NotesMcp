package app.notesmcp.android.data.reminder

import android.app.Notification
import android.app.PendingIntent
import android.content.Intent
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.MainActivity
import app.notesmcp.android.domain.reminder.Reminder
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ReminderNotificationTest {
    private val context = ApplicationProvider.getApplicationContext<android.content.Context>()
    private val secret = "Call the lawyer about the settlement"

    private fun build(from: NoticeFrom = NoticeFrom("main")): Notification {
        val open = PendingIntent.getActivity(context, 0, Intent(), PendingIntent.FLAG_IMMUTABLE)
        return reminderNotification(context, from, Reminder("k", "item1", secret), open)
    }

    private fun title(notification: Notification) = notification.extras.getCharSequence(Notification.EXTRA_TITLE)

    @Test
    fun the_notification_shows_the_title_to_a_person_who_has_unlocked_the_phone() {
        val notification = build()
        assertEquals(secret, title(notification)?.toString())
        assertEquals(Notification.VISIBILITY_PRIVATE, notification.visibility)
    }

    @Test
    fun the_version_for_a_secure_lock_screen_does_not_contain_the_task_title() {
        val public = build().publicVersion
        assertNotNull(public)
        assertFalse(title(public)?.toString().orEmpty().contains(secret))
        assertFalse(public.extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty().contains(secret))
    }

    @Test
    fun tapping_the_reminder_opens_its_task_through_the_item_link() {
        val intent = openIntent(context, NoticeFrom("work"), Reminder("k", "01M7B2D7FGZD6YR7H1PBWKYCMW", secret))
        assertEquals(Intent.ACTION_VIEW, intent.action)
        assertEquals("notesmcp://item/01M7B2D7FGZD6YR7H1PBWKYCMW", intent.dataString)
        assertEquals(MainActivity::class.java.name, intent.component?.className)
        assertFalse(intent.toUri(0).contains("lawyer"))
        assertEquals("work", intent.accountId())
    }

    @Test
    fun one_of_several_accounts_is_named_but_not_on_a_secure_lock_screen() {
        val several = build(NoticeFrom("work", "Work"))
        assertEquals("Work", several.extras.getCharSequence(Notification.EXTRA_SUB_TEXT)?.toString())
        assertEquals(null, several.publicVersion.extras.getCharSequence(Notification.EXTRA_SUB_TEXT))
        assertEquals(null, build().extras.getCharSequence(Notification.EXTRA_SUB_TEXT))
    }

    @Test
    fun the_notification_has_complete_and_snooze_buttons_that_carry_the_task() {
        val actions = build().actions
        assertEquals(listOf("Complete", "Snooze"), actions.map { it.title.toString() })
        assertTrue(build().publicVersion.actions == null)
    }
}
