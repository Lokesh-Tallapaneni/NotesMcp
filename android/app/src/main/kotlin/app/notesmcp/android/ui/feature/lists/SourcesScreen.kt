package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.LocalSearchFor
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.CheckboxRow
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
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
    val resource by viewModel.state.collectAsStateWithLifecycle()
    var opened by rememberSaveable { mutableStateOf<String?>(null) }
    val searchFor = LocalSearchFor.current
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.sources_title)) { sources ->
            sourceRows(sources, catalogState, onCatalog) { opened = it }
        }
        CatalogToast(catalogState.notice, onCatalog, Modifier.align(Alignment.BottomCenter))
    }
    val open = (resource as? ResourceState.Content)?.value?.firstOrNull { it.name == opened }
    // Kept after closing, so the sheet slides out with its content instead of vanishing.
    var shown by remember { mutableStateOf<SourceSummary?>(null) }
    if (open != null) shown = open
    shown?.let { source ->
        SourceSheet(
            source,
            catalogState,
            visible = open != null,
            onSync = { onCatalog(CatalogEvent.Run(CatalogAction.SyncSource(source.name))) },
            onDisconnect = { purge ->
                onCatalog(CatalogEvent.Run(CatalogAction.DisconnectSource(source.name, source.title, purge)))
            },
            onShowItems = searchFor?.let { search -> { query: String -> search(query) } },
            close = { opened = null },
            onAdminOnly = { onCatalog(CatalogEvent.TappedAdminOnly) }
        )
    }
}

/** Sources in use first, then those not set up under their own quiet heading. */
internal fun LazyListScope.sourceRows(
    sources: List<SourceSummary>,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit,
    onOpen: (String) -> Unit = {}
) {
    val explain = { onCatalog(CatalogEvent.TappedAdminOnly) }
    // Only a connected source of its own has something to sync.
    if (sources.any { it.isRemote && !it.unconfigured }) {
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
    }
    val (notSetUp, inUse) = sources.partition { it.unconfigured }
    items(inUse.size, key = { "source:${inUse[it].name}" }, contentType = { "source" }) { index ->
        SourceRow(inUse[index], onOpen)
    }
    if (notSetUp.isNotEmpty()) {
        item(key = "not-set-up", contentType = "header") { SectionHeader(stringResource(R.string.sources_not_set_up)) }
        items(notSetUp.size, key = { "source:${notSetUp[it].name}" }, contentType = { "source" }) { index ->
            SourceRow(notSetUp[index], onOpen)
        }
    }
}

/** A source by its own mark ("GH") with its state in words; a tap opens it. */
@Composable
private fun SourceRow(source: SourceSummary, onOpen: (String) -> Unit) {
    ListRow(
        RowContent(
            title = source.title,
            status = ItemStatus.NOTE,
            meta = sourceMeta(source),
            statusSaid = false,
            mark = source.shortCode
        ),
        onClick = { onOpen(source.name) },
        modifier = Modifier.padding(horizontal = Spacing.md)
    )
}

/** Its state in words, who it connects as, how many items, and the error when it fails. */
@Composable
private fun sourceMeta(source: SourceSummary): List<String> = listOfNotNull(
    stateWords(source),
    source.identity.ifBlank { null },
    if (source.unconfigured) null else itemsLine(source),
    source.error
)

@Composable
private fun itemsLine(source: SourceSummary): String =
    pluralStringResource(R.plurals.sources_items, source.itemsTotal, source.itemsTotal)

@Composable
private fun stateWords(source: SourceSummary): String {
    val state = sourceState(source)
    return state.count?.let { stringResource(state.label, it) } ?: stringResource(state.label)
}

/** One source: its state, counts and error, Sync now for a connected remote source, and a way to its items. */
@Composable
internal fun SourceSheet(
    source: SourceSummary,
    catalogState: CatalogUiState,
    onSync: () -> Unit,
    onShowItems: ((String) -> Unit)?,
    close: () -> Unit,
    onAdminOnly: () -> Unit = {},
    onDisconnect: (purge: Boolean) -> Unit = {},
    visible: Boolean = true
) {
    var asking by rememberSaveable { mutableStateOf(false) }
    if (asking) {
        DisconnectDialog(source, onDismiss = { asking = false }) { purge ->
            asking = false
            close()
            onDisconnect(purge)
        }
    }
    BottomSheet(visible = visible, onDismiss = close) {
        SheetTitle(source.title)
        FieldRow(stringResource(R.string.sources_state), stateWords(source))
        if (source.identity.isNotBlank()) FieldRow(stringResource(R.string.sources_account), source.identity)
        if (!source.unconfigured) {
            FieldRow(stringResource(R.string.sources_items_label), itemsLine(source))
        }
        source.error?.let { FieldRow(stringResource(R.string.sources_error), it) }
        if (source.isRemote && !source.unconfigured) {
            Guarded(catalogState.adminAvailable, onAdminOnly) {
                AppButton(stringResource(R.string.sources_sync_now), {
                    close()
                    onSync()
                }, Modifier.fillMaxWidth(), enabled = catalogState.adminAvailable, fillWidth = true)
            }
        }
        if (onShowItems != null && source.itemsTotal > 0) {
            AppButton(stringResource(R.string.sources_show_items), {
                close()
                onShowItems("source:${source.name}")
            }, Modifier.fillMaxWidth(), style = ButtonStyle.QUIET, fillWidth = true)
        }
        // Last and in the danger colour, as the web's row menu puts Disconnect… after Edit sign-in.
        if (source.isRemote && !source.unconfigured) {
            Guarded(catalogState.adminAvailable, onAdminOnly) {
                AppButton(
                    stringResource(R.string.sources_disconnect),
                    { asking = true },
                    Modifier.fillMaxWidth(),
                    style = ButtonStyle.DANGER,
                    enabled = catalogState.adminAvailable,
                    fillWidth = true
                )
            }
        }
    }
}

/** Disconnect names what stays and what changes, as the web's dialog does; deleting the items is opt-in. */
@Composable
private fun DisconnectDialog(source: SourceSummary, onDismiss: () -> Unit, onConfirm: (purge: Boolean) -> Unit) {
    val count = source.itemsTotal
    var purge by rememberSaveable { mutableStateOf(false) }
    val go = if (purge) {
        pluralStringResource(R.plurals.sources_disconnect_go_purge, count, count)
    } else {
        stringResource(R.string.sources_disconnect_go)
    }
    AppDialog(stringResource(R.string.sources_disconnect_title, source.title), onDismiss, actions = {
        AppButton(
            stringResource(R.string.action_cancel),
            LocalCloseDialog.current ?: onDismiss,
            style = ButtonStyle.QUIET
        )
        AppButton(go, { onConfirm(purge) }, style = ButtonStyle.DANGER)
    }) {
        val message = if (count > 0) {
            pluralStringResource(R.plurals.sources_disconnect_keeps, count, count, source.title)
        } else {
            stringResource(R.string.sources_disconnect_message, source.title)
        }
        AppText(message, color = AppTheme.colors.ink2)
        if (count > 0) {
            CheckboxRow(
                pluralStringResource(R.plurals.sources_disconnect_purge, count, count),
                purge,
                { purge = it },
                hint = if (purge) stringResource(R.string.sources_disconnect_purge_note) else null
            )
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
