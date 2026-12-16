package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.RepeatedChangeRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.designsystem.components.EmptyState
import java.time.ZoneId

@Composable
fun ActivityRoute(
    viewModel: ResourceViewModel<List<ChangeEntry>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    ResourceRoute(viewModel, stringResource(R.string.activity_title), modifier) { events ->
        // Activity cannot undo anything, but a change still waiting for review stays on its own line.
        activityRows(ChangeGroups.group(events, zone) { it.review == REVIEW_PENDING }, onOpen)
    }
}

private const val REVIEW_PENDING = "pending"

internal fun LazyListScope.activityRows(lines: List<ChangeLine>, onOpen: (String) -> Unit) {
    if (lines.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.activity_empty)) }
    items(
        lines.size,
        key = { index ->
            when (val line = lines[index]) {
                is ChangeLine.Single -> "event:${line.first.id}"
                is ChangeLine.Repeated -> "events:${line.first.id}"
            }
        },
        contentType = { index -> if (lines[index] is ChangeLine.Single) "event" else "events" }
    ) { index ->
        when (val line = lines[index]) {
            is ChangeLine.Single -> ChangeRow(line.first, onClick = { onOpen(line.first.itemId) })
            is ChangeLine.Repeated -> RepeatedChangeRow(line, onOpen)
        }
    }
}
