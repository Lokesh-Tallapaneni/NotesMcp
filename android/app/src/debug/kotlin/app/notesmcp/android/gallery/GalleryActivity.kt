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
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppRadio
import app.notesmcp.android.ui.designsystem.components.AppSwitch
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.Avatar
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.Fab
import app.notesmcp.android.ui.designsystem.components.ListRow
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
    var segment by remember { mutableStateOf("list") }
    var on by remember { mutableStateOf(true) }
    var checked by remember { mutableStateOf(true) }
    var text by remember { mutableStateOf("") }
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
        SegmentedControl(listOf("list" to "List", "board" to "Board"), segment, { segment = it })
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Chip("backend", trailing = "7")
            Chip("design", selected = true, onClick = {})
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
                ListRow(RowContent("${s.label} item", s, listOf("Payments revamp", "Due Nov 14"), source = "local"), {})
            }
            ListRow(RowContent("Queued task", ItemStatus.OPEN, listOf("Not sent yet"), pending = true), {})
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
    }
}
