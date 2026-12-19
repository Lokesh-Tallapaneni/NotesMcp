package app.notesmcp.android.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.appWidgetBackground
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Column
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.padding
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import app.notesmcp.android.MainActivity
import app.notesmcp.android.NotesApp
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.core.settings.isAppLocked
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.widget.WidgetState
import app.notesmcp.android.domain.widget.widgetState
import app.notesmcp.android.ui.designsystem.tokens.RadiusSet
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.flow.first

/** Today's "act now" tasks on the home screen. Tapping anywhere opens Today. Read from the phone's own copy. */
class TodayWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val container = (context.applicationContext as NotesApp).container
        val content = runCatching { container.sync.today.observe().first() }.getOrNull()
        val signedIn = container.secureStore.read()?.apiKey != null
        val state = widgetState(content, container.settings.isAppLocked, signedIn)
        val open = Intent(Intent.ACTION_VIEW, Uri.parse(DeepLink.goUri("today")), context, MainActivity::class.java)
        provideContent { GlanceTheme { Body(context, state, actionStartActivity(open)) } }
    }
}

@Composable
private fun Body(context: Context, state: WidgetState, open: androidx.glance.action.Action) {
    // Theme colours on the widget's own background, so the text reads on any wallpaper, light or dark.
    val line = TextStyle(fontSize = 13.sp, color = GlanceTheme.colors.onSurface)
    Column(
        GlanceModifier.fillMaxSize()
            .appWidgetBackground()
            .background(GlanceTheme.colors.widgetBackground)
            .cornerRadius(RadiusSet.forPalette(Palette.DEFAULT).sheet)
            .padding(Spacing.md)
            .clickable(open)
    ) {
        Text(
            context.getString(R.string.widget_title),
            style = TextStyle(fontWeight = FontWeight.Bold, fontSize = 16.sp, color = GlanceTheme.colors.onSurface)
        )
        when {
            state.signedOut -> Text(context.getString(R.string.widget_signed_out), style = line)
            state.count == 0 -> Text(context.getString(R.string.widget_empty), style = line)
            state.hidden -> Text(
                context.resources.getQuantityString(R.plurals.widget_count, state.count, state.count),
                style = line
            )
            else -> state.titles.forEach { Text(it, style = line, maxLines = 1) }
        }
        if (state.more > 0) {
            Text(
                context.getString(R.string.widget_more, state.more),
                style = TextStyle(fontSize = 13.sp, color = GlanceTheme.colors.onSurfaceVariant)
            )
        }
    }
}

class TodayWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = TodayWidget()
}
