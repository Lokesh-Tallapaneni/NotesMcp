package app.notesmcp.android.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context

/**
 * Asks the launcher to place the Today widget on the home screen (Android's own pin request, which the person
 * confirms). False when this launcher cannot do that; the widget can still be added from its widget list.
 */
fun requestPinTodayWidget(context: Context): Boolean {
    val manager = AppWidgetManager.getInstance(context)
    if (!manager.isRequestPinAppWidgetSupported) return false
    return manager.requestPinAppWidget(ComponentName(context, TodayWidgetReceiver::class.java), null, null)
}
