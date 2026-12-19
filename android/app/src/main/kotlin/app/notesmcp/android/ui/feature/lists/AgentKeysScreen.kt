package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogToast

/** Connected keys, review rules and this week's figures: settings an admin visits, not the daily Agents list. */
@Composable
fun AgentKeysRoute(
    viewModel: ResourceViewModel<AgentsOverview>,
    catalog: CatalogActionsViewModel,
    onBack: () -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.agents_keys_and_rules), onBack = onBack) { overview ->
            agentContent(overview, catalogState, catalog::onEvent)
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}
