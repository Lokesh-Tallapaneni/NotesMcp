package app.notesmcp.android.ui.navigation

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ApiMismatch
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.PhoneTabs
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.ui.common.ConnectionChip
import app.notesmcp.android.ui.common.StatusBanners
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.common.connectionChipShown
import app.notesmcp.android.ui.common.currentWindowSize
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomNavBar
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.Fab
import app.notesmcp.android.ui.designsystem.components.LocalAddButtonShown
import app.notesmcp.android.ui.designsystem.components.LocalSheetTracker
import app.notesmcp.android.ui.designsystem.components.LocalStatusChipShown
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.components.NavRail
import app.notesmcp.android.ui.designsystem.components.NavSection
import app.notesmcp.android.ui.designsystem.components.SheetTracker
import app.notesmcp.android.ui.designsystem.components.Sidebar
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.feature.settings.PhoneTabsPicker
import app.notesmcp.android.ui.feature.settings.TabsChoice

/** What the shell needs to draw; the stateful wrapper fills it from the app's state. */
data class ShellState(
    val destination: Destination,
    val counts: NavCounts?,
    val connection: ConnectionState,
    val keyRejected: Boolean,
    val canAdmin: Boolean = true,
    val phoneTabs: List<String> = PhoneTabs.DEFAULT,
    val apiMismatch: ApiMismatch? = null
)

/**
 * The frame around every top-level screen: a bottom bar with a Menu on phones, a rail from 600 dp, a sidebar from
 * 840 dp, and the status banners above the content. Stateless apart from whether the Menu sheet is open.
 */
@Composable
fun AppShell(
    state: ShellState,
    onSelect: (Destination) -> Unit,
    onSignIn: () -> Unit,
    modifier: Modifier = Modifier,
    windowSize: WindowSize = currentWindowSize(),
    onQuickAdd: (() -> Unit)? = null,
    sideInsets: WindowInsets = WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal),
    chooseTabs: (suspend (List<String>) -> AppResult<Unit>)? = null,
    onOpenProject: (String) -> Unit = {},
    addLabel: String? = null,
    accounts: AccountSwitch? = null,
    content: @Composable () -> Unit
) {
    var menuOpen by rememberSaveable { mutableStateOf(false) }
    var tabsOpen by rememberSaveable { mutableStateOf(false) }
    var accountsOpen by rememberSaveable { mutableStateOf(false) }
    val accountHeader: @Composable () -> Unit = {
        accounts?.let { switch ->
            OpenAccountRow(switch) {
                menuOpen = false
                accountsOpen = true
            }
        }
    }
    val sheets = remember { SheetTracker() }
    val pagesInUse = state.counts?.pagesInUse
    val barDestinations = Destination.phoneBar(state.phoneTabs, state.canAdmin)
    val phoneEntries = navEntries(barDestinations, state.counts) + menuEntry(state.counts, barDestinations)
    val onKey: (String) -> Unit = { key ->
        if (key == Destination.MENU_KEY) menuOpen = true else onSelect(Destination.fromKey(key))
    }
    val phoneSelected = if (state.destination in barDestinations) state.destination.name else Destination.MENU_KEY
    val body: @Composable () -> Unit = {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            StatusBanners(state.keyRejected, onSignIn)
            Box(Modifier.fillMaxSize()) {
                val addShown = onQuickAdd != null && sheets.open == 0
                val chipShown = connectionChipShown(state.connection, state.apiMismatch)
                CompositionLocalProvider(
                    LocalAddButtonShown provides addShown,
                    LocalStatusChipShown provides chipShown
                ) { content() }
                // The chip keeps clear of the + button, which is wider when it names what it adds; with no button
                // (an item or record page) it may use the whole width, so its words are not cut short.
                val density = LocalDensity.current
                var fabWidth by remember { mutableStateOf(Sizes.fab) }
                val fabDrawn = onQuickAdd != null && addShown
                ConnectionChip(
                    state.connection,
                    Modifier.align(Alignment.BottomStart).padding(
                        start = Spacing.lg,
                        end = if (fabDrawn) Spacing.lg + fabWidth + Spacing.lg else Spacing.lg,
                        bottom = Spacing.lg + (Sizes.fab - Sizes.statusChip) / 2
                    ),
                    state.apiMismatch
                )
                if (onQuickAdd != null && fabDrawn) {
                    Fab(
                        iconRes = R.drawable.ic_plus,
                        description = addLabel ?: stringResource(R.string.quick_add_title),
                        onClick = onQuickAdd,
                        modifier = Modifier
                            .align(Alignment.BottomEnd)
                            .padding(Spacing.lg)
                            .onSizeChanged { fabWidth = with(density) { it.width.toDp() } - Spacing.lg * 2 },
                        label = addLabel
                    )
                }
            }
        }
    }
    var barHeight by remember { mutableIntStateOf(0) }
    CompositionLocalProvider(LocalSheetTracker provides sheets) {
        Box(modifier.fillMaxSize().background(AppTheme.colors.bg).windowInsetsPadding(sideInsets)) {
            // One layout for every size, with the bars as optional siblings: the screen is composed in the same place
            // whatever the width, so its saved state (scroll position, open dialogs, the page read) survives a
            // rotation or a fold that switches between bottom bar, rail and sidebar.
            Row(Modifier.fillMaxSize()) {
                // The rail is the phone's bar (your tabs and Menu); the sidebar is the Menu laid open, with projects.
                if (windowSize == WindowSize.MEDIUM) NavRail(phoneEntries, phoneSelected, onKey)
                if (windowSize == WindowSize.EXPANDED) {
                    val sections = menuSections(state, pagesInUse, bar = emptyList()).map { section ->
                        NavSection(section.title?.let { stringResource(it) }, section.entries)
                    } + NavSection(null, navEntries(listOf(Destination.MENU_PINNED), state.counts))
                    Sidebar(stringResource(R.string.app_name), sections, state.destination.name, { key ->
                        MenuProjects.projectIdOf(key)?.let(onOpenProject) ?: onKey(key)
                    }, header = accountHeader)
                }
                Column(Modifier.weight(1f).fillMaxHeight()) {
                    // The bar already covers this much of the screen's bottom (navigation bar included), so the
                    // body's keyboard padding counts only the keyboard above it, as a Scaffold's content does.
                    val underBar = if (windowSize == WindowSize.COMPACT) barHeight else 0
                    Box(Modifier.weight(1f).consumeWindowInsets(WindowInsets(bottom = underBar))) { body() }
                    if (windowSize == WindowSize.COMPACT) {
                        BottomNavBar(
                            phoneEntries,
                            phoneSelected,
                            onKey,
                            modifier = Modifier.onSizeChanged { barHeight = it.height },
                            onLongPress = { tabsOpen = true }.takeIf { chooseTabs != null },
                            longPressLabel = stringResource(R.string.nav_choose_tabs)
                        )
                    }
                }
            }
            BottomSheet(visible = menuOpen, onDismiss = { menuOpen = false }) {
                MenuSheetContent(
                    groups = menuSections(state, pagesInUse, barDestinations),
                    pinned = navEntries(listOf(Destination.MENU_PINNED), state.counts).single(),
                    selectedKey = state.destination.name,
                    onSelect = { key ->
                        menuOpen = false
                        MenuProjects.projectIdOf(key)?.let(onOpenProject) ?: onSelect(Destination.fromKey(key))
                    },
                    header = accountHeader
                )
            }
            BottomSheet(visible = accountsOpen, onDismiss = { accountsOpen = false }) {
                accounts?.let { AccountsSheetContent(it) { accountsOpen = false } }
            }
            BottomSheet(visible = tabsOpen, onDismiss = { tabsOpen = false }) {
                AppText(stringResource(R.string.phone_tabs_title), style = AppTheme.type.bodyStrong)
                PhoneTabsPicker(tabsChoice(state.phoneTabs, state.canAdmin, chooseTabs))
            }
        }
    }
}

/** The Menu's groups, with the sidebar's projects under Projects (leading Workspace when Projects is on the bar). */
@Composable
private fun menuSections(
    state: ShellState,
    pagesInUse: Set<String>?,
    bar: List<Destination>
): List<MenuSection> {
    val projects = state.counts?.projects.orEmpty().map {
        NavEntry(MenuProjects.key(it.id), it.name, R.drawable.ic_projects, nested = true)
    }
    return Destination.menuGroups(state.canAdmin, pagesInUse, state.destination, bar).map { group ->
        val entries = navEntries(group.destinations, state.counts)
        val workspace = group.title == R.string.nav_group_workspace
        MenuSection(
            group.title,
            MenuProjects.under(entries, projects.takeIf { workspace }.orEmpty(), first = workspace) {
                it.key == Destination.PROJECTS.name
            }
        )
    }
}

@Composable
private fun navEntries(destinations: List<Destination>, counts: NavCounts?): List<NavEntry> = destinations.map { d ->
    val count = badgeCount(d, counts)
    val meaning = countMeaning(d)?.let { pluralStringResource(it, count, count) }
    NavEntry(d.name, stringResource(d.label), d.icon, count, meaning)
}

/**
 * The number a destination's badge shows. Only counts that mean "this needs you" get one: Today (act now), Inbox,
 * Review and Sources that need attention. Tasks and Notes count everything, so they carry none (as on the web).
 */
internal fun badgeCount(destination: Destination, counts: NavCounts?): Int = when (destination) {
    Destination.TODAY -> counts?.today ?: 0
    Destination.INBOX -> counts?.inbox ?: 0
    Destination.REVIEW -> counts?.review ?: 0
    Destination.SOURCES -> counts?.sourcesAttention ?: 0
    Destination.AGENTS -> counts?.agents ?: 0
    else -> 0
}

/** What a destination's count means, so TalkBack says "3 need action" and not just "3". */
private fun countMeaning(destination: Destination): Int? = when (destination) {
    Destination.TODAY -> R.plurals.nav_count_today
    Destination.INBOX -> R.plurals.nav_count_inbox
    Destination.REVIEW -> R.plurals.nav_count_review
    Destination.SOURCES -> R.plurals.nav_count_sources
    Destination.AGENTS -> R.plurals.nav_count_agents
    else -> null
}

/**
 * The Menu entry badges what waits for you behind it (changes to review, agents' messages to approve), so the way
 * to Review and Agents is not hidden; TalkBack names which when only one kind is waiting.
 */
@Composable
private fun menuEntry(counts: NavCounts?, bar: List<Destination>): NavEntry {
    val review = if (Destination.REVIEW in bar) 0 else counts?.review ?: 0
    val agents = if (Destination.AGENTS in bar) 0 else counts?.agents ?: 0
    val total = menuBadge(counts, bar)
    val meaning = when {
        agents == 0 -> R.plurals.nav_count_review
        review == 0 -> R.plurals.nav_count_agents
        else -> R.plurals.nav_count_menu
    }
    return NavEntry(
        Destination.MENU_KEY,
        stringResource(R.string.nav_menu),
        R.drawable.ic_menu,
        total,
        pluralStringResource(meaning, total, total)
    )
}

/** Review and Agents badge Menu only while they are behind it; a tab of their own carries its own count. */
internal fun menuBadge(counts: NavCounts?, bar: List<Destination> = Destination.phoneBar()): Int =
    (if (Destination.REVIEW in bar) 0 else counts?.review ?: 0) +
        (if (Destination.AGENTS in bar) 0 else counts?.agents ?: 0)

/** The bar's tab choice for the hold-the-bar sheet and Settings: tabs this key may open, labelled as in the Menu. */
@Composable
internal fun tabsChoice(
    chosen: List<String>,
    canAdmin: Boolean,
    choose: (suspend (List<String>) -> AppResult<Unit>)?,
    unavailable: Int? = null
): TabsChoice = TabsChoice(
    options = Destination.BAR_CHOICES.filter { canAdmin || it !in Destination.ADMIN_ONLY }
        .map { it.wire to stringResource(it.label) },
    chosen = Destination.phoneBar(chosen, canAdmin).map { it.wire },
    choose = choose,
    unavailable = unavailable
)
