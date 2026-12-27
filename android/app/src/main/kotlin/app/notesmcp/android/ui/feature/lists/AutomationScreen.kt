package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.tookText
import app.notesmcp.android.domain.model.AutomationOverview
import app.notesmcp.android.domain.model.RunDay
import app.notesmcp.android.domain.model.RunDid
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.currentLocale
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BarPair
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.StackedColumns
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.flow.Flow

/** What one automation did over the last 14 days: figures, runs a day, and what its agent changed. */
@Composable
fun AutomationRoute(
    viewModel: ResourceViewModel<AutomationOverview>,
    changes: Flow<Unit>,
    runs: RunListActions,
    links: RunLinks,
    onBack: () -> Unit
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val shown = (state as? ResourceState.Content)?.value
    val line = shown?.let { stateLine(it) }
    FollowChanges(viewModel, changes, noticeId = null)
    PageWithFoot(shown?.let { { OverviewFoot(it, runs) } }) {
        ResourceRoute(viewModel, shown?.name.orEmpty(), onBack = onBack, subtitle = { line }) {
            overview(it, links)
        }
    }
}

/** "Triage bot · you approve each run · off". */
@Composable
private fun stateLine(overview: AutomationOverview): String = listOfNotNull(
    overview.agentName.ifEmpty { null },
    overview.asksFirst?.let {
        stringResource(if (it) R.string.automation_asks_first else R.string.automation_automatic)
    },
    stringResource(R.string.automation_off).takeUnless { overview.enabled }
).joinToString(" · ")

@Composable
private fun OverviewFoot(overview: AutomationOverview, runs: RunListActions) {
    val waiting = overview.waiting
    val text = if (waiting > 0) {
        pluralStringResource(R.plurals.automation_waiting, waiting, waiting)
    } else {
        stringResource(R.string.automation_nothing_waits)
    }
    RunFoot(text) {
        overview.openRun?.let { run ->
            AppButton(stringResource(R.string.action_open), { runs.open(run) }, style = ButtonStyle.PRIMARY)
        }
    }
}

internal fun LazyListScope.overview(overview: AutomationOverview, links: RunLinks) {
    val ended = overview.ran + overview.skipped > 0
    if (ended || overview.notStarted > 0) {
        item(key = "overview-figures") { Figures(overview) }
    } else {
        item(key = "overview-none") { MutedText(stringResource(R.string.automation_no_runs)) }
    }
    if (ended) item(key = "overview-days") { Days(overview) }
    if (overview.did.isNotEmpty()) {
        item(key = "overview-did") { Did(overview.did, overview.changes, links) }
    }
    item(key = "overview-edit") {
        MutedText(stringResource(R.string.automation_edit_on_web), Modifier.padding(top = Spacing.lg))
    }
}

@Composable
private fun Figures(overview: AutomationOverview) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.md),
        horizontalArrangement = Arrangement.spacedBy(Spacing.xxl)
    ) {
        Figure(stringResource(R.string.automation_runs), overview.ran.toString())
        if (overview.skipped > 0) Figure(stringResource(R.string.automation_skipped), overview.skipped.toString())
        if (overview.notStarted > 0) {
            Figure(stringResource(R.string.automation_not_started), overview.notStarted.toString())
        }
        overview.usualSeconds?.let { Figure(stringResource(R.string.automation_usual_time), tookText(it)) }
    }
}

@Composable
private fun Figure(label: String, value: String) {
    Column(Modifier.semantics(mergeDescendants = true) {}) {
        AppText(label, style = AppTheme.type.secondary, color = AppTheme.colors.ink2)
        AppText(value, style = AppTheme.type.heading)
    }
}

/** The chart, its legend when anything was skipped, and the same figures as a table. */
@Composable
private fun Days(overview: AutomationOverview) {
    var table by rememberSaveable { mutableStateOf(false) }
    val day = DateTimeFormatter.ofPattern("d MMM", currentLocale())
    val ran = stringResource(R.string.automation_ran)
    val skipped = stringResource(R.string.automation_skipped)
    val title = stringResource(R.string.automation_days)
    val busy = overview.days.filter { it.ran + it.skipped > 0 }
    val spoken = busy.joinToString(". ") { "${day.format(it.date)}: ${dayWords(it, ran, skipped)}" }
    SectionHeader(title)
    Column(Modifier.padding(horizontal = Spacing.lg), verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        if (overview.skipped > 0) {
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.lg)) {
                LegendEntry(ran, AppTheme.colors.accent)
                LegendEntry(skipped, AppTheme.colors.lineCtl)
            }
        }
        StackedColumns(overview.days.map { BarPair(day.format(it.date), it.ran, it.skipped) }, "$title. $spoken")
        Fold(stringResource(R.string.automation_as_table), table) { table = !table }
        if (table) overview.days.forEach { TableRow(day.format(it.date), dayWords(it, ran, skipped)) }
    }
}

/** "Ran 3 · Skipped 1", the second only when there is one. */
private fun dayWords(day: RunDay, ran: String, skipped: String): String =
    "$ran ${day.ran}" + if (day.skipped > 0) " · $skipped ${day.skipped}" else ""

@Composable
private fun TableRow(day: String, words: String) {
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}) {
        AppText(day, Modifier.weight(1f), style = AppTheme.type.secondary, color = AppTheme.colors.ink2)
        AppText(words, style = AppTheme.type.secondary)
    }
}

@Composable
private fun LegendEntry(label: String, color: Color) {
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(Sizes.dot).background(color, Radii.bar))
        AppText(label, style = AppTheme.type.caption, color = AppTheme.colors.ink2)
    }
}

/** The changes counted by kind, the most first, each with a bar against the largest. */
@Composable
private fun Did(did: List<RunDid>, changes: Int, links: RunLinks) {
    val most = did.maxOf { it.count }
    SectionHeader(
        stringResource(R.string.automation_changed),
        action = stringResource(R.string.automation_see_all, changes) to links.onReview
    )
    Column(Modifier.padding(horizontal = Spacing.lg), verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        did.forEach { kind ->
            Row(
                Modifier.fillMaxWidth().semantics(mergeDescendants = true) {
                    contentDescription = "${kind.label}: ${kind.count}"
                },
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppText(kind.label, Modifier.weight(LABEL_SHARE), style = AppTheme.type.secondary, maxLines = 1)
                Box(Modifier.weight(1f)) {
                    val share = kind.count.toFloat() / most
                    Box(
                        Modifier.fillMaxWidth(share)
                            .height(Sizes.dot)
                            .background(AppTheme.colors.accent, Radii.bar)
                    )
                }
                AppText(kind.count.toString(), style = AppTheme.type.number)
            }
        }
    }
}

private const val LABEL_SHARE = 0.6f
