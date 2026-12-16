package app.notesmcp.android.data.reminder

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import androidx.core.app.NotificationManagerCompat
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Uses its own channel ids, so the app's real channels and the person's settings for them are never touched. */
@RunWith(AndroidJUnit4::class)
class NotificationChannelsTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val manager = context.getSystemService(NotificationManager::class.java)
    private val off = "test_channel_off"
    private val on = "test_channel_on"

    @Before
    fun appNotificationsOn() {
        assumeTrue(NotificationManagerCompat.from(context).areNotificationsEnabled())
    }

    @After
    fun removeTestChannels() {
        manager.deleteNotificationChannel(off)
        manager.deleteNotificationChannel(on)
    }

    @Test
    fun a_channel_the_person_switched_off_is_not_reported_as_shown() {
        manager.createNotificationChannel(NotificationChannel(off, "Off", NotificationManager.IMPORTANCE_NONE))
        assertFalse(openChannel(context, off, "Off"))
    }

    @Test
    fun a_new_channel_with_app_notifications_on_is_shown() {
        assertTrue(openChannel(context, on, "On"))
    }
}
