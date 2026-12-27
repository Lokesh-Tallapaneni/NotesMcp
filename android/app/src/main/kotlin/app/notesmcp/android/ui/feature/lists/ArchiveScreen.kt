package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.NotesPage
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchEvent
import app.notesmcp.android.ui.feature.tasks.BatchToast
import app.notesmcp.android.ui.feature.tasks.changedTheList

@Composable
fun ArchiveRoute(
    viewModel: ResourceViewModel<NotesPage>,
    catalog: CatalogActionsViewModel,
    batch: BatchActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    onLoadMore: suspend () -> AppResult<Unit> = { AppResult.Success(Unit) },
    countEmptied: suspend () -> AppResult<Int> = { AppResult.Success(0) }
) {
    val state by catalog.state.collectAsStateWithLifecycle()
    val batchState by batch.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val page = (resource as? ResourceState.Content)?.value
    val items = page?.notes.orEmpty()
    var confirming by rememberSaveable { mutableStateOf<String?>(null) }
    var menuFor by rememberSaveable { mutableStateOf<String?>(null) }
    var headerMenu by rememberSaveable { mutableStateOf(false) }
    // A restore (or its Undo) changes what is archived, so the list is read again.
    LaunchedEffect(batchState.notice?.id) { if (batchState.notice?.changedTheList() == true) viewModel.refreshNow() }
    Box(modifier) {
        // The most dangerous action waits in the header menu, so the list starts with the archived items.
        ResourceRoute(
            viewModel,
            stringResource(R.string.archive_title),
            headerEnd = {
                if (items.isNotEmpty()) ArchiveMenuButton { headerMenu = true }
            }
        ) { archived ->
            archiveRows(archived.notes, onOpen, openMenu = { menuFor = it })
            if (archived.left > 0) {
                item(key = "load-more", contentType = "load-more") {
                    LoadMoreRow(archived.left, onLoad = onLoadMore)
                }
            }
        }
        CatalogToast(state.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
        BatchToast(batchState.notice, batch::onEvent, Modifier.align(Alignment.BottomCenter))
        ArchiveMenu(
            visible = headerMenu,
            adminAvailable = state.adminAvailable,
            onAdminOnly = { catalog.onEvent(CatalogEvent.TappedAdminOnly) },
            close = { headerMenu = false }
        ) { confirming = ALL_ARCHIVED }
        ArchiveRowMenu(
            items.firstOrNull { it.id == menuFor },
            state.adminAvailable,
            onClose = { menuFor = null },
            onRestore = { note ->
                menuFor = null
                batch.onEvent(BatchEvent.RunOn(note.id, ItemAction.Restore, note.title))
            },
            onDelete = { note ->
                menuFor = null
                confirming = note.id
            },
            onTapAdminOnly = { catalog.onEvent(CatalogEvent.TappedAdminOnly) }
        )
    }
    // Emptying deletes the archived local items on the server, loaded or not, and keeps synced ones: the server
    // counts what goes, so the question names exactly that.
    var emptied by remember { mutableStateOf<Int?>(null) }
    val unreachable = stringResource(R.string.error_needs_connection)
    val onlySynced = stringResource(R.string.archive_empty_nothing_local)
    LaunchedEffect(confirming) {
        emptied = null
        if (confirming != ALL_ARCHIVED) return@LaunchedEffect
        when (val counted = countEmptied()) {
            is AppResult.Success -> if (counted.value > 0) {
                emptied = counted.value
            } else {
                confirming = null
                catalog.onEvent(CatalogEvent.Say(onlySynced))
            }
            is AppResult.Failure -> {
                confirming = null
                catalog.onEvent(CatalogEvent.Say(unreachable))
            }
        }
    }
    confirming?.let { target ->
        val title = items.firstOrNull { it.id == target }?.title
        val count = if (target == ALL_ARCHIVED) emptied ?: return@let else 1
        DeleteDialog(title, count, onClose = { confirming = null }) {
            val action = when (target) {
                ALL_ARCHIVED -> CatalogAction.EmptyArchive(count)
                else -> CatalogAction.DeleteForever(listOf(target))
            }
            catalog.onEvent(CatalogEvent.Run(action))
        }
    }
}

/**
 * Delete for good asks first and names how many go, as on the web ("Delete 1 item for good?"): one item by its
 * [title], or the whole archive of [count] items when [title] is null. Neither can be undone.
 */
@Composable
internal fun DeleteDialog(title: String?, count: Int, onClose: () -> Unit, onConfirm: () -> Unit) {
    val all = title == null
    val shown = if (all) count else 1
    ConfirmDialog(
        title = pluralStringResource(
            if (all) R.plurals.archive_empty_question else R.plurals.archive_delete_question,
            shown,
            shown
        ),
        message = if (all) {
            pluralStringResource(R.plurals.archive_empty_message, count, count)
        } else {
            stringResource(R.string.archive_delete_message, Markdown.plainTitle(title.orEmpty()))
        },
        confirmLabel = stringResource(R.string.archive_delete_confirm),
        onConfirm = {
            onClose()
            onConfirm()
        },
        onDismiss = onClose,
        cancelLabel = stringResource(R.string.action_cancel),
        danger = true
    )
}

/** The row menu: Restore (with Undo in its toast) and Delete for good (asks first; admin keys only, said up front). */
@Composable
internal fun ArchiveRowMenu(
    note: NoteSummary?,
    adminAvailable: Boolean,
    onClose: () -> Unit,
    onRestore: (NoteSummary) -> Unit,
    onDelete: (NoteSummary) -> Unit,
    onTapAdminOnly: () -> Unit
) {
    BottomSheet(visible = note != null, onDismiss = onClose) {
        if (note != null) {
            AppText(note.title, style = AppTheme.type.dialogTitle, maxLines = 2)
            AppButton(
                stringResource(R.string.archive_restore),
                { onRestore(note) },
                Modifier.fillMaxWidth(),
                style = ButtonStyle.QUIET,
                fillWidth = true
            )
            Guarded(adminAvailable, onTapAdminOnly) {
                AppButton(
                    stringResource(R.string.archive_delete_confirm),
                    { onDelete(note) },
                    Modifier.fillMaxWidth(),
                    style = ButtonStyle.DANGER,
                    fillWidth = true,
                    enabled = adminAvailable
                )
            }
        }
    }
}

private const val ALL_ARCHIVED = "*"

/** The header's ⋯; its sheet, [ArchiveMenu], is drawn outside the list, since a list row has no height to fill. */
@Composable
internal fun ArchiveMenuButton(onOpen: () -> Unit) {
    HeaderIconButton(R.drawable.ic_more, stringResource(R.string.archive_actions), onOpen)
}

/** Empty the archive, which asks first and names how many go; a key without admin is told why not. */
@Composable
internal fun ArchiveMenu(
    visible: Boolean,
    adminAvailable: Boolean,
    onAdminOnly: () -> Unit,
    close: () -> Unit,
    onEmpty: () -> Unit
) {
    BottomSheet(visible = visible, onDismiss = close) {
        MenuItem(stringResource(R.string.archive_empty_title), null, {
            close()
            if (adminAvailable) onEmpty() else onAdminOnly()
        })
    }
}

internal fun LazyListScope.archiveRows(
    items: List<NoteSummary>,
    onOpen: (String) -> Unit,
    openMenu: (String) -> Unit = {}
) {
    if (items.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.archive_empty)) }
    items(items.size, key = { "archived:${items[it].id}" }, contentType = { "archived" }) { index ->
        Row(rowMotion().fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            NoteRow(items[index], onClick = { onOpen(items[index].id) }, modifier = Modifier.weight(1f))
            HeaderIconButton(
                R.drawable.ic_more,
                stringResource(R.string.archive_row_menu, items[index].title),
                { openMenu(items[index].id) },
                Modifier.padding(end = Spacing.sm)
            )
        }
    }
}
