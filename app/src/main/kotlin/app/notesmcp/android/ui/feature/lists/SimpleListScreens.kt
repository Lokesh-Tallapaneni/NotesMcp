package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.NoteRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Tags with how many items use each. Tapping one opens Tasks filtered to that tag. */
@Composable
fun TagsRoute(viewModel: ResourceViewModel<List<TagSummary>>, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.tags_title), modifier) { tags ->
        if (tags.isEmpty()) item(key = "empty") { MutedText(stringResource(R.string.tags_empty)) }
        items(tags.size, key = { tags[it].name }, contentType = { "tag" }) { index ->
            val tag = tags[index]
            ListRow(
                RowContent("#${tag.name}", ItemStatus.NOTE, listOf(tag.itemCount.toString())),
                { onOpen(tag.name) },
                Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

/** Where items come from and whether each source is healthy. Words as well as colour for the state. */
@Composable
fun SourcesRoute(viewModel: ResourceViewModel<List<SourceSummary>>, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.sources_title), modifier) { sources ->
        items(sources.size, key = { sources[it].name }, contentType = { "source" }) { index ->
            val source = sources[index]
            val state = sourceState(source)
            ListRow(
                RowContent(
                    title = source.name,
                    status = if (state.ok) ItemStatus.DONE else ItemStatus.OVERDUE,
                    meta = listOfNotNull(
                        stringResource(state.label),
                        stringResource(R.string.sources_items, source.itemsTotal),
                        source.error
                    )
                ),
                onClick = {},
                modifier = Modifier.padding(horizontal = Spacing.md)
            )
        }
    }
}

private data class SourceState(val ok: Boolean, val label: Int)

private fun sourceState(source: SourceSummary) = when {
    source.unconfigured -> SourceState(false, R.string.sources_needs_setup)
    source.health == "red" || source.error != null -> SourceState(false, R.string.sources_failing)
    source.health == "amber" || source.health == "yellow" -> SourceState(false, R.string.sources_stale)
    !source.isRemote -> SourceState(true, R.string.sources_local)
    else -> SourceState(true, R.string.sources_ok)
}

@Composable
fun ArchiveRoute(
    viewModel: ResourceViewModel<List<NoteSummary>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, stringResource(R.string.archive_title), modifier) { items ->
        if (items.isEmpty()) item(key = "empty") { MutedText(stringResource(R.string.archive_empty)) }
        items(items.size, key = { items[it].id }, contentType = { "archived" }) { index ->
            NoteRow(items[index], onClick = { onOpen(items[index].id) })
        }
    }
}

@Composable
fun ActivityRoute(
    viewModel: ResourceViewModel<List<ChangeEntry>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    ResourceRoute(viewModel, stringResource(R.string.activity_title), modifier) { events ->
        if (events.isEmpty()) item(key = "empty") { MutedText(stringResource(R.string.activity_empty)) }
        items(events.size, key = { events[it].id }, contentType = { "event" }) { index ->
            ChangeRow(events[index], onClick = { onOpen(events[index].itemId) })
        }
    }
}

/** Which keys have connected, what each may do, and the rules that hold agent changes for review. */
@Composable
fun AgentsRoute(viewModel: ResourceViewModel<AgentsOverview>, modifier: Modifier = Modifier) {
    ResourceRoute(viewModel, stringResource(R.string.agents_title), modifier) { overview ->
        item(key = "summary") {
            FieldRow(stringResource(R.string.agents_pending), overview.pendingReview.toString())
            FieldRow(stringResource(R.string.agents_changes_week), overview.changesWeek.toString())
        }
        item(key = "keys-title") {
            SectionHeader(stringResource(R.string.agents_keys), count = overview.keys.size.toString())
        }
        items(overview.keys.size, key = { "k-${overview.keys[it].prefix}" }, contentType = { "key" }) { index ->
            val key = overview.keys[index]
            Column(
                Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                verticalArrangement = Arrangement.spacedBy(Spacing.xs)
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    AppText(
                        key.label.ifBlank {
                            key.prefix
                        },
                        modifier = Modifier.weight(1f),
                        style = AppTheme.type.bodyStrong
                    )
                    AppText(key.prefix, style = AppTheme.type.mono, color = AppTheme.colors.ink3)
                }
                MutedText(
                    listOfNotNull(
                        stringResource(key.scope.label()),
                        stringResource(R.string.agents_changes, key.changesToday, key.changesWeek),
                        key.lastUsedAt?.let { stringResource(R.string.agents_last_used, dateTime(it)) }
                    ).joinToString(" · ")
                )
            }
        }
        item(key = "rules-title") { SectionHeader(stringResource(R.string.agents_rules)) }
        items(overview.rules.size, key = { "r-${overview.rules[it].rule}" }, contentType = { "rule" }) { index ->
            val rule = overview.rules[index]
            FieldRow(
                rule.label,
                stringResource(if (rule.enabled) R.string.agents_rule_on else R.string.agents_rule_off)
            )
        }
    }
}

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}
