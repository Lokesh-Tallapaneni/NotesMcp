package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private val SEGMENT_HEIGHT = 28.dp
private val SEGMENT_PADDING = 2.dp
private val UNDERLINE_HEIGHT = 2.dp
private val UNDERLINE_INSET = 8.dp
private val FAB_ELEVATION = 4.dp

/** One entry of a [TabStrip]: label plus an optional count. */
data class TabItem(val key: String, val label: String, val count: Int? = null)

/**
 * Tabs on one line that scroll sideways, with the selected tab kept in view; it gets a 2 dp ink underline.
 * One line keeps the first list row high on a phone instead of wrapping into a second row of tabs.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun TabStrip(
    tabs: List<TabItem>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    Column(modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            tabs.forEach { tab ->
                val selected = tab.key == selectedKey
                val requester = remember { BringIntoViewRequester() }
                LaunchedEffect(selected) { if (selected) requester.bringIntoView() }
                TouchTarget(
                    onClick = { onSelect(tab.key) },
                    role = Role.Tab,
                    modifier = Modifier.bringIntoViewRequester(requester).semantics { this.selected = selected }
                ) {
                    Column(Modifier.width(IntrinsicSize.Max), horizontalAlignment = Alignment.CenterHorizontally) {
                        Row(
                            Modifier.padding(horizontal = UNDERLINE_INSET),
                            horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            AppText(
                                tab.label,
                                style = if (selected) AppTheme.type.tabSelected else AppTheme.type.body,
                                color = if (selected) colors.ink else colors.ink2,
                                maxLines = 1
                            )
                            if (tab.count != null) CountText(tab.count)
                        }
                        val line by animateColorAsState(
                            if (selected) colors.ink else androidx.compose.ui.graphics.Color.Transparent,
                            Motion.feedback(),
                            label = "tabLine"
                        )
                        Box(
                            Modifier
                                .padding(horizontal = UNDERLINE_INSET, vertical = Spacing.xs)
                                .fillMaxWidth()
                                .height(UNDERLINE_HEIGHT)
                                .background(line)
                        )
                    }
                }
            }
        }
        Divider()
    }
}

/** Compact joined buttons for choosing one value (List/Board, light/dark/system). */
@Composable
fun SegmentedControl(
    options: List<Pair<String, String>>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    Row(
        modifier
            .clip(Radii.control)
            .background(colors.selected)
            .padding(SEGMENT_PADDING),
        horizontalArrangement = Arrangement.spacedBy(SEGMENT_PADDING)
    ) {
        options.forEach { (key, label) ->
            val selected = key == selectedKey
            val fill by animateColorAsState(
                if (selected) colors.surface else androidx.compose.ui.graphics.Color.Transparent,
                Motion.feedback(),
                label = "seg"
            )
            TouchTarget(
                { onSelect(key) },
                role = Role.RadioButton,
                modifier = Modifier.semantics {
                    this.selected =
                        selected
                }
            ) {
                Box(
                    Modifier
                        .heightIn(min = SEGMENT_HEIGHT)
                        .clip(Radii.small)
                        .background(fill)
                        .padding(horizontal = Spacing.md),
                    contentAlignment = Alignment.Center
                ) {
                    AppText(
                        label,
                        style = if (selected) AppTheme.type.tabSelected else AppTheme.type.secondary,
                        color = if (selected) colors.ink else colors.ink2,
                        maxLines = 1
                    )
                }
            }
        }
    }
}

/** The round floating action button used for quick add. */
@Composable
fun Fab(iconRes: Int, description: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val colors = AppTheme.colors
    val source = remember { MutableInteractionSource() }
    val pressed = source.pressed()
    val fill by animateColorAsState(if (pressed) colors.ink2 else colors.ink, Motion.feedback(), label = "fab")
    TouchTarget(onClick, modifier, interactionSource = source) {
        Box(
            Modifier
                .pressOffset(pressed)
                .shadow(FAB_ELEVATION, CircleShape)
                .size(Sizes.fab)
                .clip(CircleShape)
                .background(fill)
                .border(Sizes.hairline, colors.ink, CircleShape)
                .semantics { contentDescription = description },
            contentAlignment = Alignment.Center
        ) { AppIcon(iconRes, tint = colors.onInk, size = 24.dp) }
    }
}
