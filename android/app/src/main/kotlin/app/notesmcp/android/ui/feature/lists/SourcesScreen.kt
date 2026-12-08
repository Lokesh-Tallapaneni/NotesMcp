package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.CatalogUiState

/** Where items come from and whether each source is healthy. Words as well as colour for the state. */
@Composable
fun SourcesRoute(
    viewModel: ResourceViewModel<List<SourceSummary>>,
    catalog: CatalogActionsViewModel,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val onCatalog = catalog::onEvent
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.sources_title)) { sources ->
            sourceRows(sources, catalogState, onCatalog)
        }
        CatalogToast(catalogState.notice, onCatalog, Modifier.align(Alignment.BottomCenter))
    }
}

internal fun LazyListScope.sourceRows(
    sources: List<SourceSummary>,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit
) {
    val explain = { onCatalog(CatalogEvent.TappedAdminOnly) }
    item(key = "sync-all", contentType = "actions") {
        Guarded(catalogState.adminAvailable, explain) {
            AppButton(
                stringResource(R.string.sources_sync_all),
                { onCatalog(CatalogEvent.Run(CatalogAction.SyncAll)) },
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = catalogState.adminAvailable
            )
        }
    }
    items(sources.size, key = { "source:${sources[it].name}" }, contentType = { "source" }) { index ->
        SourceRow(sources[index], catalogState, onCatalog)
    }
}

/** A source and its Sync now on one line, so the action sits with the status it changes. */
@Composable
private fun SourceRow(source: SourceSummary, catalogState: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    val state = sourceState(source)
    Row(Modifier.fillMaxWidth().padding(end = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
        ListRow(
            RowContent(
                title = source.title,
                status = if (state.ok) ItemStatus.DONE else ItemStatus.OVERDUE,
                meta = listOfNotNull(
                    state.count?.let { stringResource(state.label, it) } ?: stringResource(state.label),
                    pluralStringResource(R.plurals.sources_items, source.itemsTotal, source.itemsTotal),
                    source.error
                )
            ),
            onClick = {},
            modifier = Modifier.weight(1f).padding(start = Spacing.md)
        )
        if (source.isRemote) {
            Guarded(catalogState.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
                AppButton(
                    stringResource(R.string.sources_sync_now),
                    { onCatalog(CatalogEvent.Run(CatalogAction.SyncSource(source.name))) },
                    style = ButtonStyle.QUIET,
                    enabled = catalogState.adminAvailable
                )
            }
        }
    }
}

private data class SourceState(val ok: Boolean, val label: Int, val count: Int? = null)

private const val SECS_PER_MINUTE = 60L
private const val MINUTES_PER_HOUR = 60L
private const val HOURS_PER_DAY = 24L

/** How a healthy remote source says when it last synced: a string resource and the number it needs, if any. */
internal fun syncedLabel(ageSecs: Long?): Pair<Int, Int?> {
    if (ageSecs == null) return R.string.sources_synced to null
    val minutes = ageSecs / SECS_PER_MINUTE
    val hours = minutes / MINUTES_PER_HOUR
    return when {
        minutes < 1 -> R.string.sources_synced_now to null
        hours < 1 -> R.string.sources_synced_minutes to minutes.toInt()
        hours < HOURS_PER_DAY -> R.string.sources_synced_hours to hours.toInt()
        else -> R.string.sources_synced_days to (hours / HOURS_PER_DAY).toInt()
    }
}

private fun sourceState(source: SourceSummary): SourceState {
    val synced = syncedLabel(source.lastSyncAgeSecs)
    return when {
        source.unconfigured -> SourceState(false, R.string.sources_needs_setup)
        source.health == "red" || source.error != null -> SourceState(false, R.string.sources_failing)
        source.health == "amber" || source.health == "yellow" -> SourceState(false, R.string.sources_stale)
        source.health == "grey" -> SourceState(false, R.string.sources_not_synced_yet)
        !source.isRemote -> SourceState(true, R.string.sources_local)
        else -> SourceState(true, synced.first, synced.second)
    }
}
