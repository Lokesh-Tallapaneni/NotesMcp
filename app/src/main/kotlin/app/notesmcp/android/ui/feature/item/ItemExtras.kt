package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ChangeInfo
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.common.Checklist
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.opLabel
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.SearchViewModel

private const val HISTORY_SHOWN = 10

/** The parts of the item page that come from other endpoints and the controls that change relations. */
class ItemExtras(
    val history: List<ChangeInfo>,
    /** Null when the item lives on this server only: comments exist for items from connected sources. */
    val comments: List<ItemComment>?,
    /** Ticking a box in the body is an online edit, so it follows the same availability as the buttons. */
    val checklist: Checklist,
    val onRemoveLink: (String) -> Unit,
    val onRemoveWait: (String) -> Unit,
    val onAddComment: () -> Unit,
    val onRemoveTag: (String) -> Unit
) {
    val canEdit: Boolean get() = checklist.available
    val onExplain: () -> Unit get() = checklist.onExplain
}

fun LazyListScope.historySection(history: List<ChangeInfo>) {
    if (history.isEmpty()) return
    item(key = "history-title", contentType = "section") {
        SectionHeader(stringResource(R.string.item_history), count = history.size.toString())
    }
    items(history.take(HISTORY_SHOWN).size, key = { "history-$it" }, contentType = { "history" }) { index ->
        val change = history[index]
        MutedText("${opLabel(change.op)} · ${change.actor} · ${dateTime(change.at)}")
    }
}

fun LazyListScope.commentsSection(extras: ItemExtras) {
    val comments = extras.comments ?: return
    item(key = "comments-title", contentType = "section") {
        SectionHeader(stringResource(R.string.item_comments), count = comments.size.toString())
    }
    items(comments.size, key = { "comment-$it" }, contentType = { "comment" }) { index ->
        val comment = comments[index]
        Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs)) {
            AppText(comment.body)
            AppText(
                listOf(comment.author, dateTime(comment.at)).filter { it.isNotBlank() }.joinToString(" · "),
                style = AppTheme.type.caption,
                color = AppTheme.colors.ink3
            )
        }
    }
    item(key = "comment-add", contentType = "actions") {
        Guarded(extras.canEdit, extras.onExplain) {
            AppButton(
                stringResource(R.string.item_add_comment),
                extras.onAddComment,
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                enabled = extras.canEdit
            )
        }
    }
}

/** A row from a relation list with a Remove button beside it (dimmed, and explaining itself, when not available). */
@Composable
fun RemovableRow(content: RowContent, onOpen: () -> Unit, extras: ItemExtras, onRemove: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = Spacing.md), verticalAlignment = Alignment.CenterVertically) {
        ListRow(content, onOpen, Modifier.weight(1f))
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
