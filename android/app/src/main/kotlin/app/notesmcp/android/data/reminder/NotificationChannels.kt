package app.notesmcp.android.data.reminder

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import androidx.core.app.NotificationManagerCompat

/**
 * Creates the channel if it is new and says whether a notification on it would be seen: the app's notifications
 * must be on and the person must not have switched this channel off. A channel created again keeps the person's
 * setting, so a switched-off one stays off and its notices must be kept for later, not counted as shown.
 */
internal fun openChannel(context: Context, id: String, name: String): Boolean {
    if (!NotificationManagerCompat.from(context).areNotificationsEnabled()) return false
    val manager = context.getSystemService(NotificationManager::class.java)
    manager.createNotificationChannel(NotificationChannel(id, name, NotificationManager.IMPORTANCE_DEFAULT))
    return manager.getNotificationChannel(id)?.importance != NotificationManager.IMPORTANCE_NONE
}
