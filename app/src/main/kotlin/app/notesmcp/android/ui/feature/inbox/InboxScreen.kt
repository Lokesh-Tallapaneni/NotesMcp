package app.notesmcp.android.ui.feature.inbox

import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.InboxTab
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Everything waiting for you, in one list with filter tabs (spec 9.2). Reviewing changes comes with editing. */
@Composable
fun InboxRoute(viewModel: ResourceViewModel<InboxContent>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    var tab by rememberSaveable { mutableStateOf(InboxTab.ALL.name) }
    ResourceRoute(viewModel, stringResource(R.string.inbox_title), modifier) { content ->
        val selected = InboxTab.valueOf(tab)
        inboxTabs(content, selected) { tab = it.name }
        inboxSections(content, selected, onOpen)
    }
}

private fun LazyListScope.inboxTabs(content: InboxContent, selected: InboxTab, onTab: (InboxTab) -> Unit) {
    item(key = "tabs", contentType = "tabs") {
        val all = content.changes.size + content.sources.size + content.due.size
        TabStrip(
            tabs = listOf(
                TabItem(InboxTab.ALL.name, stringResource(R.string.inbox_tab_all), all),
                TabItem(InboxTab.CHANGES.name, stringResource(R.string.inbox_tab_changes), content.changes.size),
                TabItem(InboxTab.SOURCES.name, stringResource(R.string.inbox_tab_sources), content.sources.size),
                TabItem(InboxTab.DUE.name, stringResource(R.string.inbox_tab_due), content.due.size)
            ),
            selectedKey = selected.name,
            onSelect = { onTab(InboxTab.valueOf(it)) },
            modifier = Modifier.padding(horizontal = Spacing.lg)
        )
    }
}

private fun LazyListScope.inboxSections(content: InboxContent, tab: InboxTab, onOpen: (String) -> Unit) {
    val changes = if (tab == InboxTab.ALL || tab == InboxTab.CHANGES) content.changes else emptyList()
    val sources = if (tab == InboxTab.ALL || tab == InboxTab.SOURCES) content.sources else emptyList()
    val due = if (tab == InboxTab.ALL || tab == InboxTab.DUE) content.due else emptyList()
    if (changes.isEmpty() && sources.isEmpty() && due.isEmpty()) {
        item(key = "empty") { MutedText(stringResource(R.string.inbox_empty)) }
    }
    changeSection(changes, onOpen)
    sourceSection(sources)
    dueSection(due, onOpen)
}

private fun LazyListScope.changeSection(changes: List<ChangeEntry>, onOpen: (String) -> Unit) {
    if (changes.isEmpty()) return
    item(key = "changes-title") {
        SectionHeader(stringResource(R.string.inbox_tab_changes), count = changes.size.toString())
    }
    items(changes.size, key = { "c-${changes[it].id}" }, contentType = { "change" }) { index ->
        ChangeRow(changes[index], onClick = { onOpen(changes[index].itemId) })
    }
}

private fun LazyListScope.sourceSection(sources: List<SourceSummary>) {
    if (sources.isEmpty()) return
    item(key = "sources-title") {
        SectionHeader(stringResource(R.string.inbox_tab_sources), count = sources.size.toString())
    }
    items(sources.size, key = { "s-${sources[it].name}" }, contentType = { "source" }) { index ->
        val source = sources[index]
        ListRow(
            RowContent(
                source.name,
                ItemStatus.OVERDUE,
                listOfNotNull(
                    source.error ?: stringResource(R.string.sources_needs_setup)
                )
            ),
            onClick = {},
            modifier = Modifier.padding(horizontal = Spacing.md)
        )
    }
}

private fun LazyListScope.dueSection(due: List<TaskSummary>, onOpen: (String) -> Unit) {
    if (due.isEmpty()) return
    item(key = "due-title") { SectionHeader(stringResource(R.string.inbox_tab_due), count = due.size.toString()) }
    items(due.size, key = { "d-${due[it].id}" }, contentType = { "task" }) { index ->
        val task = due[index]
        ListRow(task.toRowContent(), { onOpen(task.id) }, Modifier.padding(horizontal = Spacing.md))
    }
}
