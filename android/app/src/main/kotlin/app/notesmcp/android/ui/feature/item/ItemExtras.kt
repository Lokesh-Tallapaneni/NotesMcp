package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ChangeInfo
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.common.Checklist
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.actorName
import app.notesmcp.android.ui.common.commentThread
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.historyText
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.divider
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.SearchViewModel

private const val HISTORY_SHOWN = 10

/** The parts of the item page that come from other endpoints and the controls that change relations. */
class ItemExtras(
    val history: List<ChangeInfo>,
    /** A synced item's from its provider, a local item's kept by the server. */
    val comments: List<ItemComment>,
    /** Ticking a box in the body is an online edit, so it follows the same availability as the buttons. */
    val checklist: Checklist,
    val relations: RelationEdits,
    val commentActions: CommentThreadActions,
    /** The item's project by full path ("Payments › Ledger"), when the project list is saved. */
    val projectPath: String? = null,
    /** Sets (or with null clears) the assignee; null when the item takes none here (a note, archived, synced). */
    val onAssign: ((String?) -> Unit)? = null,
    val files: AttachmentEdits,
    /** Opens the tasks with a tag, as a tap on a tag chip. */
    val onOpenTag: (String) -> Unit = {},
    val edits: InlineEdits = InlineEdits()
) {
    val canEdit: Boolean get() = checklist.available
    val onExplain: () -> Unit get() = checklist.onExplain
    val onRemoveLink: (String) -> Unit get() = relations.removeLink
    val onRemoveWait: (String) -> Unit get() = relations.removeWait
    val onRemoveTag: (String) -> Unit get() = relations.removeTag
}

/** What removing a link, a dependency or a tag does. */
class RelationEdits(val removeLink: (String) -> Unit, val removeWait: (String) -> Unit, val removeTag: (String) -> Unit)

/** The files on the item and what attaching or deleting one does. */
class AttachmentEdits(
    val list: List<ItemAttachment>,
    val onAttach: () -> Unit,
    val onDelete: (String) -> Unit,
    val onOpen: (ItemAttachment) -> Unit = {}
)

fun LazyListScope.historySection(history: List<ChangeInfo>) {
    if (history.isEmpty()) return
    item(key = "history-title", contentType = "section") {
        SectionHeader(stringResource(R.string.item_history), count = history.size.toString())
    }
    items(history.take(HISTORY_SHOWN).size, key = { "history-$it" }, contentType = { "history" }) { index ->
        val change = history[index]
        AppText(
            "${historyText(change.op, change.diff)} · ${actorName(change.actor, change.kind)} · ${dateTime(change.at)}",
            Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.xs),
            style = AppTheme.type.caption,
            color = AppTheme.colors.ink2
        )
    }
}

fun LazyListScope.commentsSection(extras: ItemExtras) = commentThread(
    "comments",
    extras.comments,
    extras.commentActions
)

/** Files, then comments; with neither, no empty headings, only their two buttons on one row. */
fun LazyListScope.filesAndComments(extras: ItemExtras) {
    if (extras.files.list.isNotEmpty() || extras.comments.isNotEmpty()) {
        attachmentsSection(extras)
        commentsSection(extras)
        return
    }
    item(key = "attach-and-comment", contentType = "actions") {
        Row(
            Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            Guarded(extras.canEdit, extras.onExplain) {
                AppButton(stringResource(R.string.item_add_attachment), extras.files.onAttach, enabled = extras.canEdit)
            }
            val comment = extras.commentActions
            Guarded(comment.canWrite, comment.onExplain) {
                AppButton(stringResource(R.string.item_add_comment), comment.onAdd, enabled = comment.canWrite)
            }
        }
    }
}

fun LazyListScope.attachmentsSection(extras: ItemExtras) {
    val files = extras.files
    // A heading only over files: "Attachments 0" was a section with nothing in it.
    if (files.list.isNotEmpty()) {
        item(key = "attachments-title", contentType = "section") {
            SectionHeader(stringResource(R.string.item_attachments), count = files.list.size.toString())
        }
    }
    items(files.list.size, key = { "attachment:${files.list[it].id}" }, contentType = { "attachment" }) {
        AttachmentRow(files.list[it], extras)
    }
    item(key = "attach", contentType = "actions") {
        Guarded(extras.canEdit, extras.onExplain) {
            AppButton(
                stringResource(R.string.item_add_attachment),
                files.onAttach,
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = extras.canEdit
            )
        }
    }
}

/** Tap the file to open it in the viewer; Remove asks first, naming the file. */
@Composable
private fun AttachmentRow(file: ItemAttachment, extras: ItemExtras) {
    var confirming by rememberSaveable(file.id) { mutableStateOf(false) }
    val kb = (file.sizeBytes / BYTES_PER_KB).coerceAtLeast(1).toInt()
    Row(Modifier.fillMaxWidth().padding(horizontal = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
        ListRow(
            RowContent(
                file.name,
                ItemStatus.NOTE,
                listOf(stringResource(R.string.attachment_size_kb, kb)),
                iconRes = R.drawable.ic_note
            ),
            { extras.files.onOpen(file) },
            Modifier.weight(1f)
        )
        Guarded(extras.canEdit, extras.onExplain) {
            AppButton(
                stringResource(R.string.action_remove),
                { confirming = true },
                style = ButtonStyle.QUIET,
                enabled = extras.canEdit
            )
        }
    }
    if (confirming) {
        ConfirmDialog(
            title = stringResource(R.string.attachment_delete_title),
            message = stringResource(R.string.attachment_delete_message, file.name),
            confirmLabel = stringResource(R.string.action_remove),
            onConfirm = {
                confirming = false
                extras.files.onDelete(file.id)
            },
            onDismiss = { confirming = false },
            cancelLabel = stringResource(R.string.action_cancel),
            danger = true
        )
    }
}

private const val BYTES_PER_KB = 1024

/** A row from a relation list with a Remove button beside it (dimmed, and explaining itself, when not available). */
@Composable
fun RemovableRow(content: RowContent, onOpen: () -> Unit, extras: ItemExtras, onRemove: () -> Unit) {
    // The divider is drawn on the whole line, so it runs under Remove too.
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.md).divider(AppTheme.colors.line),
        verticalAlignment = Alignment.CenterVertically
    ) {
        ListRow(content, onOpen, Modifier.weight(1f), divider = false)
        Guarded(extras.canEdit, extras.onExplain) {
            AppButton(
                stringResource(R.string.action_remove),
                onRemove,
                style = ButtonStyle.QUIET,
                enabled = extras.canEdit
            )
        }
    }
}

/** Searches the user's items (saved ones offline) and returns the one that was tapped. */
@Composable
fun ItemPickerSheet(
    visible: Boolean,
    title: String,
    search: SearchViewModel,
    excludeId: String,
    onPick: (String) -> Unit,
    onClose: () -> Unit
) {
    val text by search.text.collectAsStateWithLifecycle()
    val state by search.state.collectAsStateWithLifecycle()
    BottomSheet(visible = visible, onDismiss = onClose) {
        AppText(title, style = AppTheme.type.dialogTitle)
        AppTextField(text, search::onTextChanged, placeholder = stringResource(R.string.picker_placeholder))
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            when (val current = state) {
                SearchUiState.Idle -> MutedText(stringResource(R.string.picker_hint))
                SearchUiState.Loading -> MutedText(stringResource(R.string.a11y_loading))
                is SearchUiState.Error -> MutedText(stringResource(R.string.error_unknown))
                is SearchUiState.Results -> PickerRows(current.results.items, excludeId, onPick)
            }
        }
    }
}

@Composable
private fun PickerRows(items: List<NoteSummary>, excludeId: String, onPick: (String) -> Unit) {
    val shown = items.filter { it.id != excludeId && !it.archived }.take(PICKER_ROWS)
    if (shown.isEmpty()) MutedText(stringResource(R.string.picker_none))
    shown.forEach { item ->
        ListRow(
            RowContent(item.title, if (item.isTask) ItemStatus.OPEN else ItemStatus.NOTE, done = item.done),
            { onPick(item.id) }
        )
    }
}

private const val PICKER_ROWS = 6
