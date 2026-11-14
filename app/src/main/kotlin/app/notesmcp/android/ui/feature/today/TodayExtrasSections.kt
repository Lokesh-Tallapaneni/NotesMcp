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
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.opLabel
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BarChart
import app.notesmcp.android.ui.designsystem.components.BarPair
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Open work by project, the created-versus-done chart, this week, recent edits and pinned notes. */
fun LazyListScope.todayExtraSections(extras: TodayExtras, onOpenItem: (String) -> Unit) {
    if (extras.byProject.isNotEmpty()) {
        item(key = "load-title", contentType = "section") { SectionHeader(stringResource(R.string.today_by_project)) }
        items(extras.byProject.size, key = { "load-${extras.byProject[it].project}" }, contentType = { "load" }) {
            ProjectLoadRow(extras.byProject[it])
        }
    }
    if (extras.days.isNotEmpty()) {
        item(key = "chart-title", contentType = "section") { SectionHeader(stringResource(R.string.insights_chart)) }
        item(key = "chart", contentType = "chart") { ActivityChart(extras) }
    }
    item(key = "week-title", contentType = "section") { SectionHeader(stringResource(R.string.today_this_week)) }
    item(key = "week", contentType = "week") { WeekRow(extras.week) }
    if (extras.pinned.isNotEmpty()) {
        item(key = "pinned-title", contentType = "section") {
            SectionHeader(stringResource(R.string.today_pinned), count = extras.pinned.size.toString())
        }
        items(extras.pinned.size, key = { "pin-${extras.pinned[it].id}" }, contentType = { "pinned" }) { index ->
            val note = extras.pinned[index]
            ListRow(RowContent(note.title, ItemStatus.NOTE), {
                onOpenItem(note.id)
            }, Modifier.padding(horizontal = Spacing.md))
        }
    }
    if (extras.recent.isNotEmpty()) {
        item(key = "recent-title", contentType = "section") { SectionHeader(stringResource(R.string.today_recent)) }
        items(extras.recent.size, key = {
            "recent-${extras.recent[it].itemId}-${extras.recent[it].at}"
        }, contentType = { "recent" }) {
            val change = extras.recent[it]
            ListRow(
                RowContent(change.title, ItemStatus.NOTE, listOf(opLabel(change.kind), dateTime(change.at))),
                { onOpenItem(change.itemId) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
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
            AppText(
                stringResource(R.string.today_load_counts, load.open, load.overdue, load.waiting, load.done),
                style = AppTheme.type.number,
                color = AppTheme.colors.ink3
            )
        }
        ProgressBar(load.progress)
    }
}

@Composable
private fun ActivityChart(extras: TodayExtras) {
    val created = extras.days.sumOf { it.created }
    val done = extras.days.sumOf { it.done }
    BarChart(
        data = extras.days.map { BarPair(it.day, it.created, it.done) },
        firstLabel = stringResource(R.string.insights_created),
        secondLabel = stringResource(R.string.insights_done),
        description = stringResource(R.string.insights_chart_description, created, done),
        modifier = Modifier.padding(horizontal = Spacing.lg)
    )
}

@Composable
private fun WeekRow(week: WeekNumbers) {
    Column(Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm)) {
        AppText(stringResource(R.string.today_week_done, week.done, week.doneLastWeek), style = AppTheme.type.body)
        AppText(
            stringResource(R.string.today_week_open, week.open, week.overdue),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink3
        )
    }
}
