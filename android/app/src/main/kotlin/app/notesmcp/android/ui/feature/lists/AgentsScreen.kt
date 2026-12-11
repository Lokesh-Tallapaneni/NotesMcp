package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.model.ActorKind
import app.notesmcp.android.domain.model.AgentKey
import app.notesmcp.android.domain.model.AgentRule
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.RunningAgent
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.CatalogUiState

/** Which keys have connected, what each may do, and the rules that hold agent changes for review. */
@Composable
fun AgentsRoute(
    viewModel: ResourceViewModel<AgentsOverview>,
    catalog: CatalogActionsViewModel,
    onOpenTurns: (RunningAgent) -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.agents_title)) { overview ->
            overview.running?.let { runningAgents(it, catalogState, catalog::onEvent, onOpenTurns) }
            agentContent(overview, catalogState, catalog::onEvent)
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

internal fun LazyListScope.agentContent(
    overview: AgentsOverview,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit
) {
    run {
        item(key = "summary") {
            FieldRow(stringResource(R.string.agents_pending), overview.pendingReview.toString())
            FieldRow(stringResource(R.string.agents_changes_week), overview.changesWeek.toString())
        }
        item(key = "keys-title") {
            SectionHeader(stringResource(R.string.agents_keys), count = overview.keys.size.toString())
        }
        items(overview.keys.size, key = { "key:${overview.keys[it].prefix}" }, contentType = { "key" }) { index ->
            AgentKeyRow(overview.keys[index])
        }
        item(key = "rules-title") { SectionHeader(stringResource(R.string.agents_rules)) }
        items(overview.rules.size, key = { "rule:${overview.rules[it].rule}" }, contentType = { "rule" }) { index ->
            val rule = overview.rules[index]
            RuleRow(rule, catalogState, onCatalog)
        }
    }
}

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}

/** A review rule as one 56 dp switch row. Only an admin key can change it; others see it dimmed and are told why. */
@Composable
private fun RuleRow(rule: AgentRule, state: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    Guarded(state.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
        SwitchRow(
            label = rule.label,
            checked = rule.enabled,
            onCheckedChange = { onCatalog(CatalogEvent.Run(CatalogAction.SetRule(rule.rule, it, rule.label))) },
            modifier = Modifier.padding(horizontal = Spacing.lg),
            enabled = state.adminAvailable
        )
    }
}

/** Whether a key is an AI tool (its changes can be held for review) or a person's app, as the web's badge says. */
internal fun ActorKind.keyKindRes(): Int? = when (this) {
    ActorKind.AGENT -> R.string.agents_key_ai
    ActorKind.PERSON -> R.string.agents_key_person
    else -> null
}

@Composable
private fun AgentKeyRow(key: AgentKey) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.md), verticalAlignment = Alignment.CenterVertically) {
            AppText(key.label.ifBlank { key.prefix }, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
            AppText(key.prefix, style = AppTheme.type.mono, color = AppTheme.colors.ink3)
        }
        MutedText(
            listOfNotNull(
                key.kind.keyKindRes()?.let { stringResource(it) },
                stringResource(key.scope.label()),
                stringResource(R.string.agents_changes, key.changesToday, key.changesWeek),
                key.lastUsedAt?.let { stringResource(R.string.agents_last_used, dateTime(it)) }
            ).joinToString(" · ")
        )
        if (key.reach.isNotBlank()) MutedText(stringResource(R.string.agents_reaches, key.reach))
    }
}
