package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** One destination in the bottom bar, rail or sidebar. [count] shows as a badge when above zero. */
/** [countDescription] is what TalkBack reads for the count ("3 need action"); the bare number by default. */
data class NavEntry(
    val key: String,
    val label: String,
    val iconRes: Int,
    val count: Int = 0,
    val countDescription: String? = null,
    /** Drawn under the entry before it, indented and quieter (a project under Projects). */
    val nested: Boolean = false
)

/** A group of sidebar entries under an optional heading (Workspace, System), as the web sidebar groups them. */
data class NavSection(val title: String?, val entries: List<NavEntry>)

private val BAR_ICON = 20.dp
private val BADGE_MIN = 16.dp

// The badge starts just inside the icon's top-right corner and grows rightwards, so "99+" never covers the icon.
private val BADGE_START = Spacing.md + BAR_ICON - 6.dp

/** Phone navigation: equal tabs along the bottom, the current one in ink and semi-bold, no indicator pill. */
@Composable
fun BottomNavBar(
    entries: List<NavEntry>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier,
    onLongPress: (() -> Unit)? = null,
    longPressLabel: String? = null
) {
    val colors = AppTheme.colors
    val slots = remember { mutableStateMapOf<String, Rect>() }
    var origin by remember { mutableStateOf(Offset.Zero) }
    Column(modifier.background(colors.surface)) {
        Divider()
        // Each item is at least the bar height and may grow with the font; the bar wraps them. An item must not use
        // fillMaxHeight here: the bar has no fixed height, so that would stretch it over the whole screen.
        Box(Modifier.fillMaxWidth().onGloballyPositioned { origin = it.positionInWindow() }) {
            SlidingChip(slots[selectedKey], origin, colors.selected, Radii.full, NAV_PILL_TAG)
            Row(Modifier.fillMaxWidth().navigationBarsPadding(), verticalAlignment = Alignment.CenterVertically) {
                entries.forEach { entry ->
                    val selected = entry.key == selectedKey
                    val tint by animateColorAsState(
                        if (selected) colors.ink else colors.ink2,
                        Motion.feedback(Motion.FAST),
                        label = "navTint"
                    )
                    // As on the web, the current place's icon takes the palette's accent; its label stays ink.
                    val iconTint by animateColorAsState(
                        if (selected) colors.accent else colors.ink2,
                        Motion.feedback(Motion.FAST),
                        label = "navIconTint"
                    )
                    // Holding any tab (Menu too) opens the choice of tabs; TalkBack offers it as an action.
                    TouchTarget(
                        onClick = { onSelect(entry.key) },
                        role = Role.Tab,
                        onLongClick = onLongPress,
                        onLongClickLabel = longPressLabel,
                        modifier = Modifier
                            .weight(1f)
                            .heightIn(min = Sizes.tabBarHeight)
                            .semantics { this.selected = selected }
                    ) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(2.dp)
                        ) {
                            // The selected place gets a pill behind its icon that slides from where it was. The label
                            // keeps one weight so its width never changes and a long label at large font cannot push
                            // into its neighbour. The pill slot is measured before the padding, around the icon.
                            Box {
                                Box(
                                    Modifier
                                        .clip(Radii.full)
                                        .onGloballyPositioned { slots[entry.key] = it.boundsInWindow() }
                                        .padding(horizontal = Spacing.md, vertical = Spacing.xxs)
                                ) {
                                    AppIcon(entry.iconRes, tint = iconTint, size = BAR_ICON)
                                }
                                CountBadge(
                                    entry.count,
                                    Modifier.align(Alignment.TopStart).offset(x = BADGE_START, y = (-4).dp),
                                    entry.countDescription
                                )
                            }
                            AppText(
                                entry.label,
                                modifier = Modifier.padding(horizontal = Spacing.xxs),
                                style = AppTheme.type.caption,
                                color = tint,
                                maxLines = 1
                            )
                        }
                    }
                }
            }
        }
    }
}

/** Test tag of the pill that slides behind the chosen bottom-bar item. */
const val NAV_PILL_TAG = "nav-pill"

/** Tablet navigation: a narrow column of icon-over-label entries (600 dp to 840 dp). */
@Composable
fun NavRail(
    entries: List<NavEntry>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val colors = AppTheme.colors
    Row(modifier.fillMaxHeight().background(colors.sidebar)) {
        Column(
            Modifier.width(
                Sizes.navRailWidth
            ).fillMaxHeight().statusBarsPadding().verticalScroll(rememberScrollState()).padding(vertical = Spacing.md),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            entries.forEach { entry ->
                val selected = entry.key == selectedKey
                TouchTarget(
                    onClick = { onSelect(entry.key) },
                    role = Role.Tab,
                    modifier = Modifier.fillMaxWidth().semantics { this.selected = selected }
                ) {
                    Column(
                        Modifier
                            .clip(Radii.control)
                            .background(if (selected) colors.selected else colors.sidebar)
                            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        // The selected place gets a pill behind its icon; the label keeps one weight so its width
                        // never changes and a long label at large font cannot push into its neighbour.
                        // Only the pill is clipped: the badge sits outside it, so it is never cut.
                        Box {
                            Box(
                                Modifier
                                    .clip(Radii.full)
                                    .background(if (selected) colors.selected else Color.Transparent)
                                    .padding(horizontal = Spacing.md, vertical = Spacing.xxs)
                            ) {
                                AppIcon(
                                    entry.iconRes,
                                    tint = if (selected) colors.accent else colors.ink2,
                                    size = BAR_ICON
                                )
                            }
                            CountBadge(
                                entry.count,
                                Modifier.align(Alignment.TopStart).offset(x = BADGE_START, y = (-4).dp),
                                entry.countDescription
                            )
                        }
                        AppText(
                            entry.label,
                            modifier = Modifier.padding(horizontal = Spacing.xxs),
                            style = AppTheme.type.caption,
                            color = if (selected) colors.ink else colors.ink2,
                            maxLines = 1
                        )
                    }
                }
            }
        }
        Box(Modifier.width(Sizes.hairline).fillMaxHeight().background(colors.line))
    }
}

/** Desktop-style navigation: brand, then grouped, labelled rows with the count on the right (840 dp and wider). */
@Composable
fun Sidebar(
    brand: String,
    sections: List<NavSection>,
    selectedKey: String,
    onSelect: (String) -> Unit,
    modifier: Modifier = Modifier,
    header: @Composable () -> Unit = {}
) {
    val colors = AppTheme.colors
    Row(modifier.fillMaxHeight().background(colors.sidebar)) {
        Column(
            Modifier.width(
                Sizes.sidebarWidth
            ).fillMaxHeight().statusBarsPadding().verticalScroll(rememberScrollState()).padding(Spacing.md),
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            AppText(
                brand,
                style = AppTheme.type.sectionTitle,
                modifier = Modifier.padding(horizontal = Spacing.sm, vertical = Spacing.md)
            )
            header()
            sections.forEach { section ->
                section.title?.let { title ->
                    AppText(
                        title,
                        modifier = Modifier.padding(start = Spacing.sm, top = Spacing.md).semantics { heading() },
                        style = AppTheme.type.secondary,
                        color = colors.ink3
                    )
                }
                section.entries.forEach { entry -> SidebarRow(entry, entry.key == selectedKey) { onSelect(entry.key) } }
            }
        }
        Box(Modifier.width(Sizes.hairline).fillMaxHeight().background(colors.line))
    }
}

@Composable
private fun SidebarRow(entry: NavEntry, selected: Boolean, onClick: () -> Unit) {
    val colors = AppTheme.colors
    TouchTarget(
        onClick = onClick,
        role = Role.Tab,
        modifier = Modifier.fillMaxWidth().semantics { this.selected = selected }
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = Sizes.control)
                .clip(Radii.control)
                .background(if (selected) colors.selected else colors.sidebar)
                .padding(start = if (entry.nested) Spacing.sm + Spacing.xl else Spacing.sm, end = Spacing.sm),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppIcon(entry.iconRes, tint = colors.ink2)
            AppText(
                entry.label,
                modifier = Modifier.weight(1f),
                style = AppTheme.type.body.copy(fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal),
                maxLines = 1
            )
            if (entry.count > 0) CountText(entry)
        }
    }
}

/** Small red count on top of an icon. Draws nothing for zero. */
@Composable
fun CountBadge(count: Int, modifier: Modifier = Modifier, description: String? = null) {
    if (count <= 0) return
    val colors = AppTheme.colors
    AppText(
        text = if (count > MAX_BADGE) "$MAX_BADGE+" else count.toString(),
        style = AppTheme.type.caption.copy(fontWeight = FontWeight.Medium),
        color = colors.onInk,
        modifier = modifier
            .semantics { contentDescription = description ?: count.toString() }
            // A minimum, not a fixed height: large system text grows the pill instead of cutting its digits off.
            .heightIn(min = BADGE_MIN)
            .clip(Radii.full)
            .background(colors.signal)
            .border(Sizes.hairline, colors.signal, Radii.full)
            .padding(horizontal = Spacing.xs)
    )
}

private const val MAX_BADGE = 99

/** A count beside a menu or sidebar entry, read out with its meaning. */
@Composable
fun CountText(entry: NavEntry) {
    AppText(
        entry.count.toString(),
        Modifier.semantics { contentDescription = entry.countDescription ?: entry.count.toString() },
        style = AppTheme.type.number,
        color = AppTheme.colors.ink3
    )
}
