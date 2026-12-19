package app.notesmcp.android.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.provideContent
import androidx.glance.layout.Column
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.padding
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import app.notesmcp.android.MainActivity
import app.notesmcp.android.NotesApp
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.isAppLocked
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.widget.WidgetState
import app.notesmcp.android.domain.widget.widgetState
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.flow.first

/** Today's "act now" tasks on the home screen. Tapping anywhere opens Today. Read from the phone's own copy. */
class TodayWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val container = (context.applicationContext as NotesApp).container
        val content = runCatching { container.sync.today.observe().first() }.getOrNull()
        val state = widgetState(content, container.settings.isAppLocked)
        val open = Intent(Intent.ACTION_VIEW, Uri.parse(DeepLink.goUri("today")), context, MainActivity::class.java)
        provideContent { Body(context, state, actionStartActivity(open)) }
    }
}

@Composable
private fun Body(context: Context, state: WidgetState, open: androidx.glance.action.Action) {
    Column(GlanceModifier.fillMaxSize().padding(Spacing.md).clickable(open)) {
        Text(
            context.getString(R.string.widget_title),
            style = TextStyle(fontWeight = FontWeight.Bold, fontSize = 16.sp)
        )
        when {
            state.count == 0 -> Text(context.getString(R.string.widget_empty), style = TextStyle(fontSize = 13.sp))
            state.hidden -> Text(
                context.resources.getQuantityString(R.plurals.widget_count, state.count, state.count),
                style = TextStyle(fontSize = 13.sp)
            )
            else -> state.titles.forEach { Text(it, style = TextStyle(fontSize = 13.sp), maxLines = 1) }
        }
    }
}

class TodayWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = TodayWidget()
}
