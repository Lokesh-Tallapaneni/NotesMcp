package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.format.dueDay
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.RepeatedChangeRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.dayWords
import app.notesmcp.android.ui.common.rowWords
import app.notesmcp.android.ui.designsystem.components.EmptyState
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

@Composable
fun ActivityRoute(
    viewModel: ResourceViewModel<List<ChangeEntry>>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    ResourceRoute(viewModel, stringResource(R.string.activity_title), modifier) { events ->
        // Activity cannot undo anything, but a change still waiting for review stays on its own line.
        activityRows(ChangeGroups.group(events, zone) { it.review == REVIEW_PENDING }, zone, onOpen)
    }
}

private const val REVIEW_PENDING = "pending"

internal fun LazyListScope.activityRows(
    lines: List<ChangeLine>,
    zone: ZoneId = ZoneOffset.UTC,
    onOpen: (String) -> Unit
) {
    if (lines.isEmpty()) item(key = "empty") { EmptyState(stringResource(R.string.activity_empty)) }
    // A heading per day, as on the web, so each row says only its time.
    var lastDay: LocalDate? = null
    lines.forEach { line ->
        val day = dueDay(line.first.at, zone)
        if (day != null && day != lastDay) {
            lastDay = day
            // The feed can return to a day (16, 15, 16), so the heading's key carries its first event too.
            item(key = "day-$day-${line.first.id}", contentType = "section") {
                SectionHeader(dayWords(day, rowWords()))
            }
        }
        when (line) {
            is ChangeLine.Single -> item(key = "event:${line.first.id}", contentType = "event") {
                ChangeRow(line.first, onClick = { onOpen(line.first.itemId) }, timeOnly = day != null)
            }
            is ChangeLine.Repeated -> item(key = "events:${line.first.id}", contentType = "events") {
                RepeatedChangeRow(line, onOpen, timeOnly = day != null)
            }
        }
    }
}
