package app.notesmcp.android.ui.feature.today

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ProjectLoad
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.opLabel
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/**
 * Open work by project (the busiest few, then a way on to Insights), pinned notes and recent edits. The activity
 * chart and the week's numbers live on Insights only. Every key starts with "extras-" so none can collide with the
 * task sections above (act, hold, snooze).
 */
fun LazyListScope.todayExtraSections(extras: TodayExtras, onOpenItem: (String) -> Unit, onOpenInsights: () -> Unit) {
    loadSection(extras, onOpenInsights)
    pinnedSection(extras, onOpenItem)
    recentSection(extras, onOpenItem)
}

private const val LOAD_ROWS_SHOWN = 3

private fun LazyListScope.loadSection(extras: TodayExtras, onOpenInsights: () -> Unit) {
    if (extras.byProject.isEmpty()) return
    val shown = extras.byProject.take(LOAD_ROWS_SHOWN)
    item(key = "extras-load-title", contentType = "section") {
        SectionHeader(stringResource(R.string.today_by_project))
    }
    items(shown.size, key = { "extras-load:$it" }, contentType = { "load" }) { ProjectLoadRow(shown[it]) }
    item(key = "extras-load-more", contentType = "link") {
        LinkRow(stringResource(R.string.today_see_insights), onOpenInsights)
    }
}

private fun LazyListScope.pinnedSection(extras: TodayExtras, onOpenItem: (String) -> Unit) {
    if (extras.pinned.isEmpty()) return
    item(key = "extras-pinned-title", contentType = "section") {
        SectionHeader(stringResource(R.string.today_pinned), count = extras.pinned.size.toString())
    }
    items(extras.pinned.size, key = { "extras-pin:${extras.pinned[it].id}" }, contentType = { "pinned" }) { index ->
        val note = extras.pinned[index]
        ListRow(RowContent(note.title, ItemStatus.NOTE), {
            onOpenItem(note.id)
        }, Modifier.padding(horizontal = Spacing.md))
    }
}

private fun LazyListScope.recentSection(extras: TodayExtras, onOpenItem: (String) -> Unit) {
    if (extras.recent.isEmpty()) return
    item(key = "extras-recent-title", contentType = "section") { SectionHeader(stringResource(R.string.today_recent)) }
    items(
        extras.recent.size,
        key = { "extras-recent:$it" },
        contentType = { "recent" }
    ) {
        val change = extras.recent[it]
        ListRow(
            RowContent(
                change.title,
                ItemStatus.NOTE,
                listOf(opLabel(change.kind), dateTime(change.at)),
                // A change can be to a task or a note; the glyph only marks the line, as the web's event mark.
                statusSaid = false
            ),
            { onOpenItem(change.itemId) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}

@Composable
private fun ProjectLoadRow(load: ProjectLoad) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            AppText(load.project, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
            AppText(loadText(load), style = AppTheme.type.number, color = AppTheme.colors.ink3)
        }
        ProgressBar(load.progress)
    }
}

/** One count of a project's load, ready to be said ("3 open"). */
internal data class LoadCount(val label: Int, val value: Int)

/** Only the counts that are not zero, so a quiet project reads short. */
internal fun loadCounts(load: ProjectLoad): List<LoadCount> = listOf(
    LoadCount(R.string.today_load_open, load.open),
    LoadCount(R.string.today_load_overdue, load.overdue),
    LoadCount(R.string.today_load_waiting, load.waiting),
    LoadCount(R.string.today_load_done, load.done)
).filter { it.value > 0 }

@Composable
private fun loadText(load: ProjectLoad): String =
    loadCounts(load).map { stringResource(it.label, it.value) }.joinToString(" · ")
