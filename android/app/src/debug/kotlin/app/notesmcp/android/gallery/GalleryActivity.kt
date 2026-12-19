package app.notesmcp.android.gallery

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.GraphLayouts
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppRadio
import app.notesmcp.android.ui.designsystem.components.AppSwitch
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Avatar
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.BottomNavBar
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.Fab
import app.notesmcp.android.ui.designsystem.components.FlatListRow
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.PendingBadge
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.components.Skeleton
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.icons.StatusIcon
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.map.GraphCanvas

/** Debug-only page that shows every design system component, for comparing with the design boards. */
class GalleryActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { AppTheme { Gallery() } }
    }
}

@Composable
private fun Gallery() {
    var tab by remember { mutableStateOf("all") }
    var manyTab by remember { mutableStateOf("Everything") }
    var segment by remember { mutableStateOf("list") }
    var on by remember { mutableStateOf(true) }
    var checked by remember { mutableStateOf(true) }
    var text by remember { mutableStateOf("") }
    var bar by remember { mutableStateOf("TODAY") }
    var dialog by remember { mutableStateOf(false) }
    Column(
        Modifier
            .fillMaxSize()
            .background(AppTheme.colors.bg)
            .safeDrawingPadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        AppText("Component gallery", style = AppTheme.type.pageTitleCompact)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AppButton("Default", {})
            AppButton("Primary", {}, style = ButtonStyle.PRIMARY)
            AppButton("Quiet", {}, style = ButtonStyle.QUIET)
            AppButton("Delete", {}, style = ButtonStyle.DANGER)
        }
        AppButton("Disabled", {}, enabled = false)
        TabStrip(listOf(TabItem("all", "All", 34), TabItem("open", "Open", 12), TabItem("done", "Done", 22)), tab, {
            tab =
                it
        })
        val manyTabs = listOf("Everything", "Needs attention", "Today", "Upcoming", "Waiting", "Done", "Archived")
        TabStrip(manyTabs.map { TabItem(it, it) }, manyTab, { manyTab = it })
        SegmentedControl(listOf("list" to "List", "board" to "Board"), segment, { segment = it })
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Chip("backend", trailing = "7")
            Chip("design", selected = true, onClick = {})
            Chip("#urgent", onClick = {}, onRemove = {}, removeDescription = "Remove tag #urgent")
            PendingBadge()
            Avatar("LT", isAgent = false)
            Avatar("AG", isAgent = true)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            AppSwitch(on, { on = it })
            AppCheckbox(checked, { checked = it })
            AppRadio(selected = checked, onClick = { checked = !checked })
        }
        AppTextField(text, { text = it }, label = "Server address", placeholder = "http://192.168.1.10:8765")
        AppTextField("", {}, label = "API key", error = "That key was not accepted")
        Panel {
            ItemStatus.entries.forEach { s ->
                ListRow(
                    RowContent(
                        "${stringResource(s.label)} item",
                        s,
                        listOf("Payments revamp", "Due Nov 14"),
                        source = "local"
                    ),
                    {
                    }
                )
            }
            ListRow(RowContent("Queued task", ItemStatus.OPEN, listOf("Not sent yet"), pending = true), {})
            // The tap-to-complete circle, on both row kinds, beside a row without it.
            ListRow(RowContent("Pay rent", ItemStatus.OVERDUE, due = "2 days overdue"), {}, onComplete = {})
            FlatListRow(RowContent("Pay rent", ItemStatus.OPEN, listOf("Home")), {}, onComplete = {})
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { ItemStatus.entries.forEach { StatusIcon(it) } }
        Banner("You are offline. Showing saved data.", tone = BannerTone.WARNING)
        Banner("2 changes need your attention.", tone = BannerTone.ERROR, actionLabel = "Review", onAction = {})
        ProgressBar(0.4f)
        Skeleton()
        Skeleton(height = 40.dp)
        EmptyState("Nothing here yet", body = "Tasks you create appear here.", actionLabel = "Add a task", onAction = {
        })
        Fab(R.drawable.ic_plus, "Add", {})
        AppText("Bottom bar (tap to slide the pill)", style = AppTheme.type.secondary)
        BottomNavBar(
            listOf(
                NavEntry("TODAY", "Today", R.drawable.ic_today),
                NavEntry("INBOX", "Inbox", R.drawable.ic_inbox, count = 3),
                NavEntry("TASKS", "Tasks", R.drawable.ic_tasks),
                NavEntry("NOTES", "Notes", R.drawable.ic_notes)
            ),
            bar,
            { bar = it }
        )
        AppButton("Open a dialog", { dialog = true })
        if (dialog) {
            ConfirmDialog("Delete this task?", "This cannot be undone.", "Delete", {
                dialog = false
            }, { dialog = false })
        }
        AppText("Map graph (long titles, drag and pinch)", style = AppTheme.type.secondary)
        GraphCanvas(SAMPLE_GRAPH, {}, Modifier.height(360.dp))
    }
}

private fun sampleNode(id: String, title: String, status: TaskStatus) =
    GraphNode(id, title, status, null, null, 0, 0, "local")

private val SAMPLE_GRAPH = GraphLayouts.layered(
    Graph(
        listOf(
            sampleNode(
                "a",
                "Draft the quarterly plan and share it with finance and the leadership team",
                TaskStatus.DONE
            ),
            sampleNode("b", "Review the vendor contracts that expire in the first quarter", TaskStatus.OVERDUE),
            sampleNode("c", "Short one", TaskStatus.OPEN),
            sampleNode(
                "d",
                "Book travel for the offsite in Lisbon including the rail pass and hotel",
                TaskStatus.WAITING
            ),
            sampleNode("e", "Send the final agenda", TaskStatus.OPEN),
            sampleNode("f", "Reconcile expenses", TaskStatus.OPEN)
        ),
        listOf("a" to "b", "a" to "c", "b" to "d", "c" to "d", "d" to "e", "c" to "f")
    )
)
