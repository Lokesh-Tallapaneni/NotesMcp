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
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.renameOrMerge
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import app.notesmcp.android.ui.feature.projects.NameDialog

/** Tags with how many items use each. Tapping one opens Tasks filtered to that tag. */
@Composable
fun TagsRoute(
    viewModel: ResourceViewModel<List<TagSummary>>,
    catalog: CatalogActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    val loaded = (resource as? ResourceState.Content)?.value.orEmpty()
    var managing by rememberSaveable { mutableStateOf<String?>(null) }
    var dialog by rememberSaveable { mutableStateOf(TagDialog.NONE) }
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.tags_title)) { tags ->
            val newButton: @Composable () -> Unit = {
                Guarded(catalogState.available, { catalog.onEvent(CatalogEvent.TappedUnavailable) }) {
                    AppButton(
                        stringResource(R.string.tags_new),
                        { dialog = TagDialog.CREATE },
                        Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                        enabled = catalogState.available
                    )
                }
            }
            tagRows(tags, newButton, onOpen) { managing = it }
        }
        TagMenu(managing, catalogState, catalog::onEvent, { managing = null }) { dialog = it }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
    if (dialog == TagDialog.CREATE) {
        NameDialog(
            stringResource(R.string.tags_new_title),
            stringResource(R.string.tag_name_label),
            "",
            onSave = { name ->
                dialog = TagDialog.NONE
                catalog.onEvent(CatalogEvent.Run(CatalogAction.CreateTag(name)))
            },
            onDismiss = { dialog = TagDialog.NONE }
        )
    }
    val closeDialog = {
        dialog = TagDialog.NONE
        managing = null
    }
    TagDialogs(managing, loaded, dialog, closeDialog, catalog::onEvent)
    // Kept after closing, so the merge sheet slides out with its content instead of vanishing.
    var merging by remember { mutableStateOf<String?>(null) }
    if (dialog == TagDialog.MERGE && managing != null) merging = managing
    merging?.let { from ->
        TagMergeFlow(from, loaded, closeDialog, visible = dialog == TagDialog.MERGE) { into ->
            catalog.onEvent(CatalogEvent.Run(CatalogAction.MergeTag(from, into)))
        }
    }
}

/** Every row key carries a prefix, so a tag named like a fixed row ("new", "footer") cannot collide with it. */
internal fun LazyListScope.tagRows(
    tags: List<TagSummary>,
    newButton: @Composable () -> Unit,
    onOpen: (String) -> Unit,
    onManage: (String) -> Unit
) {
    item(key = "new", contentType = "actions") { newButton() }
    if (tags.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.tags_empty)) }
    items(tags.size, key = { "tag:${tags[it].name}" }, contentType = { "tag" }) { index ->
        val tag = tags[index]
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            ListRow(
                RowContent(
                    "#${tag.name}",
                    ItemStatus.NOTE,
                    listOf(itemsLine(tag.itemCount)),
                    iconRes = R.drawable.ic_tags,
                    statusSaid = false
                ),
                { onOpen(tag.name) },
                Modifier.weight(1f).padding(start = Spacing.md),
                onLongClick = { onManage(tag.name) }
            )
            // Rename, Merge and Delete are in plain sight, not only behind a long-press.
            HeaderIconButton(
                R.drawable.ic_more,
                stringResource(R.string.tag_actions, tag.name),
                { onManage(tag.name) },
                Modifier.padding(end = Spacing.sm)
            )
        }
    }
}

private enum class TagDialog { NONE, CREATE, RENAME, MERGE, DELETE }

@Composable
private fun TagMenu(
    tag: String?,
    state: CatalogUiState,
    onEvent: (CatalogEvent) -> Unit,
    close: () -> Unit,
    open: (TagDialog) -> Unit
) {
    val explain = { onEvent(CatalogEvent.TappedUnavailable) }
    val choose = { which: TagDialog ->
        if (state.available) open(which) else explain()
    }
    BottomSheet(visible = tag != null && !state.busy, onDismiss = close) {
        AppText("#${tag.orEmpty()}", style = AppTheme.type.dialogTitle)
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.action_rename), {
                choose(TagDialog.RENAME)
            }, Modifier.fillMaxWidth(), ButtonStyle.QUIET, state.available, fillWidth = true)
        }
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.tag_merge), {
                choose(TagDialog.MERGE)
            }, Modifier.fillMaxWidth(), ButtonStyle.QUIET, state.available, fillWidth = true)
        }
        Guarded(state.available, explain) {
            AppButton(stringResource(R.string.tag_delete), {
                choose(TagDialog.DELETE)
            }, Modifier.fillMaxWidth(), ButtonStyle.DANGER, state.available, fillWidth = true)
        }
    }
}

/** "321 items", as the web writes a tag's count. */
@Composable
private fun itemsLine(count: Int): String = pluralStringResource(R.plurals.tags_item_count, count, count)

/** Merge [from]: pick one of the other [tags] (with how many items each has), then confirm what will happen. */
@Composable
internal fun TagMergeFlow(
    from: String,
    tags: List<TagSummary>,
    close: () -> Unit,
    visible: Boolean = true,
    onMerge: (String) -> Unit
) {
    var into by rememberSaveable(from) { mutableStateOf<String?>(null) }
    LaunchedEffect(visible) { if (!visible) into = null }
    val picked = into
    // Always composed, so picking a tag or closing lets the sheet slide out.
    BottomSheet(visible = visible && picked == null, onDismiss = close) {
        SheetTitle(stringResource(R.string.tag_merge_title, from))
        tags.filter { it.name != from }.forEach { tag ->
            ChoiceButton("#${tag.name} · ${itemsLine(tag.itemCount)}") { into = tag.name }
        }
    }
    if (!visible || picked == null) return
    val count = tags.firstOrNull { it.name == from }?.itemCount ?: 0
    ConfirmDialog(
        title = stringResource(R.string.tag_merge_confirm_title, from, picked),
        message = pluralStringResource(R.plurals.tag_merge_message, count, count, from, picked),
        confirmLabel = stringResource(R.string.tag_merge_action),
        onConfirm = {
            close()
            onMerge(picked)
        },
        onDismiss = close,
        cancelLabel = stringResource(R.string.action_cancel)
    )
}

@Composable
private fun TagDialogs(
    tag: String?,
    tags: List<TagSummary>,
    dialog: TagDialog,
    close: () -> Unit,
    onEvent: (CatalogEvent) -> Unit
) {
    if (tag == null) return
    when (dialog) {
        // Merge is composed by TagsRoute, so its sheet can leave with an exit.
        TagDialog.NONE, TagDialog.CREATE, TagDialog.MERGE -> Unit
        TagDialog.RENAME -> NameDialog(
            stringResource(R.string.tag_rename_title),
            stringResource(R.string.tag_name_label),
            tag,
            onSave = { name ->
                close()
                onEvent(CatalogEvent.Run(renameOrMerge(tag, name, tags.map { it.name })))
            },
            onDismiss = close
        )
        TagDialog.DELETE -> ConfirmDialog(
            // Names how many items lose the tag, as the web's toast does.
            title = (tags.firstOrNull { it.name == tag }?.itemCount ?: 0).let { uses ->
                if (uses > 0) {
                    pluralStringResource(R.plurals.tag_delete_from, uses, tag, uses)
                } else {
                    stringResource(R.string.tag_delete_title, tag)
                }
            },
            message = stringResource(R.string.tag_delete_message),
            confirmLabel = stringResource(R.string.tag_delete),
            onConfirm = {
                close()
                onEvent(CatalogEvent.Run(CatalogAction.DeleteTag(tag)))
            },
            onDismiss = close,
            cancelLabel = stringResource(R.string.action_cancel),
            danger = true
        )
    }
}
