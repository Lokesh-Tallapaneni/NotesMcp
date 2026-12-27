package app.notesmcp.android.ui.feature.projects

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.state.ToggleableState
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.storedTagName
import app.notesmcp.android.domain.edit.undo
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes

/** A dialog with one text field and Cancel / Save, used to rename a project or tag and to name a merge target. */
@Composable
fun NameDialog(
    title: String,
    label: String,
    initial: String,
    onSave: (String) -> Unit,
    onDismiss: () -> Unit,
    maxLength: Int? = null,
    extra: @Composable () -> Unit = {},
    /** Why the typed name cannot be used (a sibling already has it), checked before sending; null when fine. */
    taken: @Composable (String) -> String? = { null },
    /** The server's refusal of the last save, shown under the field until the name changes. */
    serverError: String? = null
) {
    var text by rememberSaveable(initial) { mutableStateOf(initial) }
    var refusedFor by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(serverError) { if (serverError != null) refusedFor = text }
    val tooLong = maxLength != null && text.trim().length > maxLength
    val clash = taken(text)
    val error = when {
        tooLong -> stringResource(R.string.name_too_long, maxLength ?: 0, text.trim().length)
        clash != null -> clash
        serverError != null && refusedFor == text -> serverError
        else -> null
    }
    AppDialog(title, onDismiss, actions = {
        AppButton(stringResource(R.string.action_cancel), onDismiss, style = ButtonStyle.QUIET)
        AppButton(
            stringResource(R.string.action_save),
            { onSave(text) },
            style = ButtonStyle.PRIMARY,
            enabled = text.isNotBlank() && text != initial && error == null
        )
    }) {
        AppTextField(text, { text = it }, label = label, error = error)
        extra()
    }
}

/** The message after a rename, archive or merge: what happened, or why it did not. */
@Composable
fun CatalogToast(notice: CatalogNotice?, onEvent: (CatalogEvent) -> Unit, modifier: Modifier = Modifier) {
    val done = (notice as? CatalogNotice.Done)?.action
    val restored = done as? CatalogAction.UnarchiveProject
    val removedView = done as? CatalogAction.DeleteView
    val deleted = done?.deletedCount()
    val text = when {
        notice == null -> ""
        removedView != null -> stringResource(R.string.notice_removed_view, removedView.name)
        restored != null && (notice as CatalogNotice.Done).movedToRoot ->
            stringResource(R.string.notice_restored_top, restored.name)
        restored != null -> stringResource(R.string.notice_restored, restored.name)
        notice is CatalogNotice.Done && notice.stillRunning -> stringResource(R.string.notice_sync_running)
        deleted != null -> pluralStringResource(R.plurals.notice_deleted_items, deleted, deleted)
        notice is CatalogNotice.Done && notice.stillConnected ->
            stringResource(R.string.notice_still_connected, (done as? CatalogAction.DisconnectSource)?.title.orEmpty())
        notice is CatalogNotice.Done -> notice.namedDone()?.let { (res, names) -> namedText(res, names) }
            ?: stringResource(notice.action.doneLabel())
        // A name clash names the clashing project, in the server's words.
        notice is CatalogNotice.Failed -> (notice.error as? AppError.Conflict)?.message?.ifBlank { null }
            ?: notice.error.message()
        notice is CatalogNotice.NeedsAdmin -> stringResource(R.string.error_admin_only)
        notice is CatalogNotice.Busy -> stringResource(R.string.error_catalog_busy)
        notice is CatalogNotice.Said -> notice.text
        notice is CatalogNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
        else -> ""
    }
    // Undo of a restore archives the project again; of a removed view saves it again; of an archived chat restores it.
    val undo = done?.undo()?.let { back -> { onEvent(CatalogEvent.Run(back)) } }
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text, undo) },
        onDismiss = { id -> onEvent(CatalogEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

/** The toast of a finished action; a run that waits for its turn says so instead of "Started". */
internal fun CatalogNotice.Done.namedDone(): Pair<Int, List<String>>? =
    (action as? CatalogAction.StartRun)?.takeIf { queued }?.let { R.string.notice_run_queued to listOf(it.title) }
        ?: action.namedDone()

/** How many items an emptied archive lost, for "Deleted 2 items" as on the web; null for anything else. */
internal fun CatalogAction.deletedCount(): Int? = (this as? CatalogAction.EmptyArchive)?.count

/**
 * What a done action says when it can name what it changed, in the web's words ("Created: Ops", "Created #ops",
 * "Renamed #a to #b"); null when the name is not known here, and the short label is used.
 */
internal fun CatalogAction.namedDone(): Pair<Int, List<String>>? = when (this) {
    is CatalogAction.CreateProject -> R.string.notice_created_named to listOf(name)
    is CatalogAction.CreateTag -> R.string.notice_created_tag to listOf(storedTagName(name))
    is CatalogAction.RenameProject -> R.string.notice_renamed_named to listOf(name)
    is CatalogAction.SetProjectTarget ->
        (if (target == null) R.string.notice_target_cleared else R.string.notice_target_set) to listOf(name)
    is CatalogAction.RenameTag -> renamedTag(name, storedTagName(newName))
    is CatalogAction.MergeTag -> R.string.notice_merged_tag to listOf(name, storedTagName(into))
    is CatalogAction.DeleteTag -> R.string.notice_deleted_tag to listOf(name)
    is CatalogAction.ArchiveProject -> (R.string.notice_archived_named to listOf(name)).takeIf { name.isNotBlank() }
    is CatalogAction.UnarchiveProject -> (R.string.notice_restored_named to listOf(name)).takeIf { name.isNotBlank() }
    is CatalogAction.StarProject ->
        (if (starred) R.string.notice_starred_named else R.string.notice_unstarred_named) to listOf(name)
    is CatalogAction.SaveView -> R.string.notice_saved_view_named to listOf(name.trim())
    is CatalogAction.RenameView -> R.string.notice_renamed_view_named to listOf(name.trim())
    is CatalogAction.SetRule -> (if (enabled) R.string.notice_rule_on else R.string.notice_rule_off) to listOf(label)
    is CatalogAction.RunAgent -> action.doneNamed() to listOf(name)
    is CatalogAction.DisconnectSource ->
        (if (purge) R.string.notice_disconnected_purged else R.string.notice_disconnected) to listOf(title)
    is CatalogAction.StartRun -> R.string.notice_agent_started to listOf(title)
    is CatalogAction.SkipRun -> R.string.notice_run_skipped to listOf(title)
    is CatalogAction.ArchiveChat -> R.string.notice_archived_named to listOf(title)
    is CatalogAction.RestoreChat -> R.string.notice_restored_named to listOf(title)
    is CatalogAction.RestoreGroup -> R.string.notice_restored_named to listOf(name)
    is CatalogAction.SendHeld -> sentHeld(messageIds.size, to, preview)
    is CatalogAction.DeclineHeld -> R.string.agents_toast_not_sent to listOf(author, to)
    else -> null
}

/** "Sent to Reviewer: please review" for one, as in the chat; "Sent 3 waiting messages" for several. */
private fun sentHeld(count: Int, to: String, preview: String): Pair<Int, List<String>> =
    if (count == 1) {
        R.string.agents_toast_sent to listOf(to, preview)
    } else {
        R.string.agents_toast_sent_all to listOf(count.toString())
    }

/** A rename that only changes capitals keeps the tag, and says so, as on the web. */
private fun renamedTag(name: String, stored: String): Pair<Int, List<String>> =
    if (stored == name) {
        R.string.notice_tag_stays to listOf(name)
    } else {
        R.string.notice_renamed_tag to listOf(name, stored)
    }

@Composable
private fun namedText(res: Int, names: List<String>): String = when (names.size) {
    0 -> stringResource(res)
    1 -> stringResource(res, names[0])
    else -> stringResource(res, names[0], names[1])
}

private fun CatalogAction.doneLabel(): Int = when (this) {
    is CatalogAction.CreateProject, is CatalogAction.CreateTag -> R.string.notice_done_created
    is CatalogAction.RenameProject, is CatalogAction.RenameTag, is CatalogAction.RenameView ->
        R.string.notice_done_renamed
    is CatalogAction.ArchiveProject -> R.string.notice_done_archive
    is CatalogAction.UnarchiveProject, is CatalogAction.StarProject, is CatalogAction.SetProjectTarget ->
        R.string.notice_done_saved
    is CatalogAction.MoveProject -> R.string.notice_done_moved
    is CatalogAction.MergeTag -> R.string.notice_done_merged
    is CatalogAction.DeleteTag, is CatalogAction.DeleteView -> R.string.notice_done_deleted
    is CatalogAction.SaveView -> R.string.notice_done_saved
    is CatalogAction.SetRule -> R.string.notice_done_saved
    is CatalogAction.DeleteForever, is CatalogAction.EmptyArchive -> R.string.notice_done_deleted
    is CatalogAction.SyncSource, CatalogAction.SyncAll -> R.string.notice_done_synced
    is CatalogAction.DisconnectSource -> R.string.notice_done_saved
    is CatalogAction.RunAgent -> action.doneNamed()
    is CatalogAction.StartRun -> R.string.notice_agent_started
    is CatalogAction.SkipRun -> R.string.notice_run_skipped
    is CatalogAction.ArchiveChat -> R.string.notice_done_archive
    is CatalogAction.RestoreChat, is CatalogAction.RestoreGroup, is CatalogAction.SendHeld,
    is CatalogAction.DeclineHeld -> R.string.notice_done_saved
}

/** "Started: Planner", as the web says it. */
private fun AgentMainAction.doneNamed(): Int = when (this) {
    AgentMainAction.START -> R.string.notice_agent_started
    AgentMainAction.STOP -> R.string.notice_agent_stopped
    AgentMainAction.RESTART -> R.string.notice_agent_restarted
    AgentMainAction.STOP_ANSWER -> R.string.notice_answer_stopped
}

/**
 * A name or place dialog that waits for its action: success closes it, a name clash ([AppError.Conflict]) stays in the
 * dialog as [error] (and not as a toast), any other failure closes it and shows the toast.
 */
class PendingCatalog internal constructor() {
    var waiting by mutableStateOf(false)
    var error by mutableStateOf<String?>(null)
}

@Composable
fun rememberPendingCatalog(notice: CatalogNotice?, onEvent: (CatalogEvent) -> Unit, close: () -> Unit): PendingCatalog {
    val pending = remember { PendingCatalog() }
    LaunchedEffect(notice?.id) {
        if (!pending.waiting || notice == null) return@LaunchedEffect
        pending.waiting = false
        val clash = ((notice as? CatalogNotice.Failed)?.error as? AppError.Conflict)?.message
        if (clash != null) {
            pending.error = clash
            onEvent(CatalogEvent.DismissNotice(notice.id))
        } else {
            pending.error = null
            close()
        }
    }
    return pending
}

/** A project's star: filled when starred. Tapping it stars or unstars, and the toast's Undo takes it back. */
@Composable
internal fun StarToggle(
    project: ProjectSummary,
    starred: Boolean,
    available: Boolean,
    onCatalog: (CatalogEvent) -> Unit
) {
    val colors = AppTheme.colors
    val label = stringResource(if (starred) R.string.project_unstar else R.string.project_star, project.name)
    Guarded(available, { onCatalog(CatalogEvent.TappedUnavailable) }) {
        TouchTarget(
            onClick = { onCatalog(CatalogEvent.Run(CatalogAction.StarProject(project.id, project.name, !starred))) },
            enabled = available,
            toggleState = ToggleableState(starred),
            description = label
        ) {
            AppIcon(
                if (starred) R.drawable.ic_star_filled else R.drawable.ic_star,
                tint = if (starred) colors.wait else colors.ink3,
                size = Sizes.iconMd
            )
        }
    }
}
