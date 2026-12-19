package app.notesmcp.android.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.ui.unit.sp
import androidx.glance.ColorFilter
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.appWidgetBackground
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.padding
import androidx.glance.layout.size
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
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.flow.first

/**
 * Today's "act now" tasks on the home screen. Tapping the list opens Today; the + opens the new-item sheet, the
 * Quick Settings tile's way in (the app lock still asks first). Read from the phone's own copy.
 */
class TodayWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val container = (context.applicationContext as NotesApp).container
        val content = runCatching { container.sync.today.observe().first() }.getOrNull()
        val signedIn = container.secureStore.read()?.apiKey != null
        val state = widgetState(content, container.settings.isAppLocked, signedIn)
        val open = Intent(Intent.ACTION_VIEW, Uri.parse(DeepLink.goUri("today")), context, MainActivity::class.java)
        val add = Intent(context, MainActivity::class.java)
            .setAction(MainActivity.ACTION_NEW_ITEM)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        provideContent {
            GlanceTheme {
                Body(context, state, actionStartActivity(open), actionStartActivity(add).takeUnless { state.signedOut })
            }
        }
    }
}

@Composable
private fun Body(
    context: Context,
    state: WidgetState,
    open: androidx.glance.action.Action,
    add: androidx.glance.action.Action?
) {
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
        Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                context.getString(R.string.widget_title),
                GlanceModifier.defaultWeight(),
                style = TextStyle(fontWeight = FontWeight.Bold, fontSize = 16.sp, color = GlanceTheme.colors.onSurface)
            )
            if (add != null) {
                // 48 dp to tap, the icon drawn at 24 inside it.
                Image(
                    ImageProvider(R.drawable.ic_plus),
                    context.getString(R.string.widget_add),
                    GlanceModifier.size(Sizes.touchTarget).padding(Spacing.md).clickable(add),
                    colorFilter = ColorFilter.tint(GlanceTheme.colors.onSurface)
                )
            }
        }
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
