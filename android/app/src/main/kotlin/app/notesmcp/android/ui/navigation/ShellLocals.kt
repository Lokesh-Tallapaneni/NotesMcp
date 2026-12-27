package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.di.AccountContainer
import app.notesmcp.android.domain.format.WikiLinks
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.search.RecentSearches
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.LocalAppClock
import app.notesmcp.android.ui.common.LocalAttachmentLinks
import app.notesmcp.android.ui.common.LocalNoteImages
import app.notesmcp.android.ui.common.LocalOpenSearch
import app.notesmcp.android.ui.common.LocalProjectPeople
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.LocalSearchFor
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.LocalSwipeConfig
import app.notesmcp.android.ui.common.LocalWikiLinks
import app.notesmcp.android.ui.common.NoteImageLoader
import app.notesmcp.android.ui.common.QuickAddLauncher
import app.notesmcp.android.ui.common.RecentProjects
import app.notesmcp.android.ui.common.SwipeConfig
import app.notesmcp.android.ui.designsystem.components.LocalSourceCount
import app.notesmcp.android.ui.designsystem.components.LocalSources
import app.notesmcp.android.ui.designsystem.components.LocalToastClearance
import app.notesmcp.android.ui.designsystem.components.LocalToastTurn
import app.notesmcp.android.ui.designsystem.components.SourceLabel
import app.notesmcp.android.ui.designsystem.components.ToastClearance
import app.notesmcp.android.ui.designsystem.components.ToastTurn
import app.notesmcp.android.ui.feature.attachment.decodeImage
import kotlinx.coroutines.withContext

/** The values every screen reads from the shell: zone, swipes, sources, links, recent picks, the add button. */
@Composable
internal fun ShellLocals(
    container: AccountContainer,
    account: Account,
    sources: List<SourceSummary>?,
    openQuickAdd: QuickAddLauncher?,
    openSearch: (() -> Unit)?,
    onOpen: (DetailRoute) -> Unit,
    /** A [[Title]] link to a note not on the phone becomes a search for the title. */
    onSearchFor: (String) -> Unit,
    content: @Composable () -> Unit
) {
    val savedNotes = rememberNotes(container)
    RefreshMyName(container)
    val projectPeople = remember(container) { { id: String -> container.people.forProject(id) } }
    val recentProjects by container.settings.recentProjects.collectAsStateWithLifecycle()
    val swipeStart by container.settings.swipeStart.collectAsStateWithLifecycle()
    val swipeEnd by container.settings.swipeEnd.collectAsStateWithLifecycle()
    val noteImages = remember(container) {
        NoteImageLoader { url ->
            (container.attachmentFiles.noteImage(url) as? AppResult.Success)?.let { file ->
                withContext(container.dispatchers.io) { decodeImage(file.value) }
            }
        }
    }
    CompositionLocalProvider(
        LocalQuickAdd provides openQuickAdd,
        LocalToastClearance provides remember { ToastClearance() },
        LocalToastTurn provides remember { ToastTurn() },
        LocalOpenSearch provides openSearch,
        LocalSearchFor provides onSearchFor,
        LocalServerZone provides ServerDay.zoneOf(account.serverTimezone),
        LocalSwipeConfig provides SwipeConfig(swipeStart, swipeEnd),
        LocalAppClock provides container.clock,
        LocalSourceCount provides enabledSourceCount(sources),
        LocalSources provides remember(sources) { sourceLabels(sources) },
        // [[Title]] opens the saved note of that title.
        LocalWikiLinks provides { title ->
            WikiLinks.resolve(title, savedNotes)?.let { onOpen(DetailRoute.Item(it)) } ?: onSearchFor(title)
        },
        LocalNoteImages provides noteImages,
        LocalAttachmentLinks provides { id, name -> onOpen(DetailRoute.Attachment(id, name, "", 0)) },
        LocalProjectPeople provides projectPeople,
        LocalRecentProjects provides RecentProjects(recentProjects) { id ->
            container.settings.setRecentProjects(RecentSearches.add(container.settings.recentProjects.value, id))
        },
        content = content
    )
}

/** My name is read once per session; Tasks and Settings follow the saved copy. */
@Composable
private fun RefreshMyName(container: AccountContainer) {
    val people = container.people
    LaunchedEffect(people) { people.me().refresh() }
}

@Composable
private fun rememberNotes(container: AccountContainer): List<NoteSummary> {
    val resource = remember(container) { container.readRepository.notes() }
    val saved by remember(resource) { resource.observe() }.collectAsStateWithLifecycle(initialValue = null)
    return saved?.value.orEmpty()
}

/** Sources that are set up; one that is listed but not configured holds no items, so it is not counted. */
internal fun enabledSourceCount(sources: List<SourceSummary>?): Int = sources?.count { !it.unconfigured } ?: 0

/** Each source's registry title and tag, for rows to name it. */
internal fun sourceLabels(sources: List<SourceSummary>?): Map<String, SourceLabel> =
    sources.orEmpty().associate { it.name to SourceLabel(it.title, it.shortCode) }
