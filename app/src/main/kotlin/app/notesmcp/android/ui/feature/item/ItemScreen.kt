package app.notesmcp.android.ui.feature.item

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.LinkInfo
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.RelatedItem
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MarkdownView
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.common.opLabel
import app.notesmcp.android.ui.common.toItemStatus
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SourceTag
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.StatusIcon
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Opens an item (task or note) and everything around it: status, body, details, relations and links. */
@Composable
fun ItemRoute(
    viewModel: ResourceViewModel<ItemDetail>,
    actions: ItemActionsViewModel,
    clock: () -> ClockContext,
    onBack: () -> Unit,
    onOpenItem: (String) -> Unit,
    onOpenProject: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val actionState by actions.state.collectAsStateWithLifecycle()
    val resource by viewModel.state.collectAsStateWithLifecycle()
    var sheet by rememberSaveable { mutableStateOf(ItemSheet.NONE) }
    Box(modifier) {
        ResourceRoute(
            viewModel = viewModel,
            title = stringResource(R.string.item_title),
            onBack = onBack,
            subtitle = { null }
        ) { detail ->
            itemContent(detail, onOpenItem, onOpenProject) {
                ItemActionBar(detail, actionState, actions::onEvent, onOpenSheet = { sheet = it })
            }
        }
        (resource as? ResourceState.Content)?.value?.let { detail ->
            ItemActionSheets(detail, actionState, clock(), sheet, { sheet = it }, actions::onEvent)
        }
        ActionToast(actionState.notice, actions::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

fun LazyListScope.itemContent(
    detail: ItemDetail,
    onOpenItem: (String) -> Unit,
    onOpenProject: (String) -> Unit,
    actionBar: @Composable () -> Unit = {}
) {
    item(key = "headline", contentType = "headline") { Headline(detail) }
    item(key = "actions", contentType = "actions") { actionBar() }
    if (detail.body.isNotBlank()) {
        item(key = "body", contentType = "body") { MarkdownView(detail.body, Modifier.padding(top = Spacing.md)) }
        if (detail.bodyTruncated) item(key = "truncated") { MutedText(stringResource(R.string.item_body_truncated)) }
    }
    item(key = "details-title") { SectionHeader(stringResource(R.string.item_details)) }
    item(key = "details", contentType = "details") { Details(detail, onOpenProject) }
    detail.progress?.let { progress ->
        item(key = "progress") {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                verticalAlignment = Alignment.CenterVertically
            ) {
                ProgressBar(progress.done.toFloat() / progress.total, Modifier.weight(1f))
                AppText(
                    stringResource(R.string.item_progress, progress.done, progress.total),
                    modifier = Modifier.padding(start = Spacing.md),
                    style = AppTheme.type.number
                )
            }
        }
    }
    related("children", R.string.item_subtasks, detail.children, onOpenItem)
    related("waits", R.string.item_waits_on, detail.waitsOn, onOpenItem)
    related("holds", R.string.item_holds_up, detail.holdsUp, onOpenItem)
    links("links", R.string.item_links, detail.links, onOpenItem)
    links("backlinks", R.string.item_linked_from, detail.backlinks, onOpenItem)
    detail.lastChange?.let { change ->
        item(key = "last-change") {
            MutedText(stringResource(R.string.item_last_change, change.actor, opLabel(change.op), dateTime(change.at)))
        }
    }
}

@Composable
private fun Headline(detail: ItemDetail) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        StatusIcon(detail.status?.toItemStatus() ?: ItemStatus.NOTE)
        AppText(statusText(detail), style = AppTheme.type.bodyStrong, modifier = Modifier.weight(1f))
        if (detail.archived) {
            AppText(
                stringResource(R.string.item_archived),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3
            )
        }
        SourceTag(detail.source)
    }
    AppText(detail.title, modifier = Modifier.padding(horizontal = Spacing.lg), style = AppTheme.type.sectionTitle)
}

@Composable
private fun statusText(detail: ItemDetail): String = when {
    !detail.isTask -> stringResource(R.string.item_note)
    detail.done -> stringResource(R.string.status_done)
    detail.status == TaskStatus.OVERDUE ->
        pluralStringResource(R.plurals.row_overdue_days, detail.daysOverdue, detail.daysOverdue)
    detail.status == TaskStatus.WAITING -> stringResource(R.string.status_waiting)
    else -> stringResource(R.string.status_open)
}

@Composable
private fun Details(detail: ItemDetail, onOpenProject: (String) -> Unit) {
    Column {
        detail.projectName?.let { name ->
            val id = detail.projectId
            if (id != null) {
                FieldRow(stringResource(R.string.item_project), name)
                AppButton(stringResource(R.string.item_open_project), {
                    onOpenProject(id)
                }, Modifier.padding(horizontal = Spacing.sm), style = ButtonStyle.QUIET)
            } else {
                FieldRow(stringResource(R.string.item_project), name)
            }
        }
        detail.dueAt?.let { FieldRow(stringResource(R.string.item_due), dateTime(it)) }
        detail.snoozedUntil?.let { FieldRow(stringResource(R.string.item_snoozed_until), dateTime(it)) }
        detail.priority?.let { FieldRow(stringResource(R.string.item_priority), stringResource(it.labelRes())) }
        if (detail.tags.isNotEmpty()) {
            FieldRow(
                stringResource(R.string.item_tags),
                detail.tags.joinToString(" ") {
                    "#$it"
                }
            )
        }
        FieldRow(stringResource(R.string.item_created), dateTime(detail.createdAt))
        FieldRow(stringResource(R.string.item_updated), dateTime(detail.updatedAt))
        if (detail.externalUrl.isNotBlank()) FieldRow(stringResource(R.string.item_external), detail.externalUrl)
    }
}

internal fun Priority.labelRes(): Int = when (this) {
    Priority.URGENT -> R.string.priority_urgent
    Priority.HIGH -> R.string.priority_high
    Priority.MEDIUM -> R.string.priority_medium
    Priority.LOW -> R.string.priority_low
}

private fun LazyListScope.related(key: String, title: Int, items: List<RelatedItem>, onOpen: (String) -> Unit) {
    if (items.isEmpty()) return
    item(key = "$key-title") { SectionHeader(stringResource(title), count = items.size.toString()) }
    items(items.size, key = { "$key-${items[it].id}" }, contentType = { "related" }) { index ->
        val related = items[index]
        ListRow(
            RowContent(
                title = related.title,
                status = when {
                    related.done -> ItemStatus.DONE
                    related.status == TaskStatus.WAITING -> ItemStatus.WAITING
                    related.status == TaskStatus.OVERDUE -> ItemStatus.OVERDUE
                    else -> ItemStatus.OPEN
                },
                source = related.source,
                done = related.done
            ),
            { onOpen(related.id) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}

private fun LazyListScope.links(key: String, title: Int, items: List<LinkInfo>, onOpen: (String) -> Unit) {
    if (items.isEmpty()) return
    item(key = "$key-title") { SectionHeader(stringResource(title), count = items.size.toString()) }
    items(items.size, key = { "$key-${items[it].id}-${items[it].type}" }, contentType = { "link" }) { index ->
        val link = items[index]
        ListRow(
            RowContent(
                link.title,
                ItemStatus.NOTE,
                listOf(link.type.replace('_', ' ')).filter {
                    it.isNotBlank()
                },
                source = link.source
            ),
            { onOpen(link.id) },
            Modifier.padding(horizontal = Spacing.md)
        )
    }
}
