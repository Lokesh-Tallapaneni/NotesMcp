package app.notesmcp.android.ui.feature.quickadd

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.domain.edit.PickDate
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.domain.quickadd.QuickAdd
import app.notesmcp.android.domain.quickadd.QuickAddParser
import app.notesmcp.android.ui.feature.item.ClockContext
import java.time.LocalDate
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class QuickAddUiState(
    val text: String = "",
    val isTask: Boolean = true,
    val projects: List<ProjectSummary> = emptyList(),
    val projectId: String? = null,
    val parsed: QuickAdd = QuickAddParser.parse("", LocalDate.ofEpochDay(0)),
    val saving: Boolean = false,
    val error: AppError? = null,
    /** Set after a save so the sheet can close. */
    val saved: Boolean = false,
    /** Whether the server answered; offline the sheet says the item waits on the phone. */
    val online: Boolean = true,
    /** The save happened offline, so the item is queued and not sent yet. */
    val savedOffline: Boolean = false,
    /** What was captured, for the toast that names it and offers Undo. */
    val added: AddedItem? = null,
    /** The kind the screen that opened the sheet lists (null: any), which names the sheet. */
    val openedAs: Boolean? = null
)

sealed interface QuickAddEvent {
    data class TextChanged(val text: String) : QuickAddEvent

    data class TypeChanged(val isTask: Boolean) : QuickAddEvent

    /** The sheet was opened from a screen that lists [asTask]'s kind; taken once per draft. */
    data class Opened(val asTask: Boolean?) : QuickAddEvent

    data class ProjectChosen(val id: String?) : QuickAddEvent

    /** Text shared from another app: fills an empty line, and is added after anything already typed. */
    data class Shared(val text: String) : QuickAddEvent

    /** Takes a recognised word back out so it stays in the title (tapping its highlight). */
    data class Unrecognise(val word: String) : QuickAddEvent

    data object Save : QuickAddEvent
}

private const val SAVED_TEXT = "text"
private const val SAVED_IS_TASK = "isTask"
private const val SAVED_PROJECT = "projectId"
private const val SAVED_OPENED_AS = "openedAs"
private val SPACING = Regex("\\s+")
private val WORD = Regex("\\S+")

/**
 * The capture line and what it means. Saving writes to the outbox first, so it works with no connection; the sheet
 * closes as soon as the item is queued. The draft is kept in [savedState], so it survives the process being killed.
 */
class QuickAddViewModel(
    private val outbox: OutboxRepository,
    /** Now and the server's zone: a typed "tomorrow" is the server's tomorrow, at midnight there (E-B7). */
    private val clock: () -> ClockContext,
    private val savedState: SavedStateHandle = SavedStateHandle(),
    online: Flow<Boolean> = flowOf(true)
) : ViewModel() {
    /** The line read now: a time on its own is today or tomorrow, and "project:" words name [projects]. */
    private fun read(text: String, projects: List<ProjectSummary>): QuickAdd = clock().let { c ->
        val here = c.now.atZone(c.zone)
        QuickAddParser.parse(text, here.toLocalDate(), here.toLocalTime()) { ProjectTree.match(it, projects) != null }
    }

    private val mutable = MutableStateFlow(
        savedState.get<String>(SAVED_TEXT).orEmpty().let { text ->
            QuickAddUiState(
                text = text,
                isTask = savedState.get<Boolean>(SAVED_IS_TASK) ?: true,
                projectId = savedState.get<String>(SAVED_PROJECT),
                openedAs = savedState.get<Boolean>(SAVED_OPENED_AS),
                parsed = read(text, emptyList())
            )
        }
    )
    val state: StateFlow<QuickAddUiState> = mutable

    init {
        viewModelScope.launch { online.collect { up -> mutable.update { it.copy(online = up) } } }
        viewModelScope.launch {
            mutable.collect {
                savedState[SAVED_TEXT] = it.text
                savedState[SAVED_IS_TASK] = it.isTask
                savedState[SAVED_PROJECT] = it.projectId
            }
        }
    }

    /** The projects to choose from, once they are known. */
    fun setProjects(projects: List<ProjectSummary>) {
        // A "project:" word typed before the list arrived is read again against it.
        mutable.update { it.copy(projects = projects, parsed = read(it.text, projects)) }
    }

    fun onEvent(event: QuickAddEvent) {
        when (event) {
            is QuickAddEvent.TextChanged -> mutable.update { it.withText(event.text) }
            is QuickAddEvent.Shared -> mutable.update { it.withText(appended(it.text, event.text)) }
            is QuickAddEvent.TypeChanged -> mutable.update { it.copy(isTask = event.isTask) }
            is QuickAddEvent.Opened -> opened(event.asTask)
            is QuickAddEvent.ProjectChosen -> mutable.update { it.copy(projectId = event.id) }
            is QuickAddEvent.Unrecognise -> mutable.update { it.withText(markedPlain(it.text, event.word)) }
            QuickAddEvent.Save -> save()
        }
    }

    // A rebuilt screen sends Opened again; the draft already took its kind, which the user may have changed since.
    private fun opened(asTask: Boolean?) {
        if (savedState.contains(SAVED_OPENED_AS)) return
        savedState[SAVED_OPENED_AS] = asTask
        if (asTask != null) mutable.update { it.copy(openedAs = asTask, isTask = asTask) }
    }

    /**
     * [draft] with the recognised [phrase] marked plain. The chip joins its words with one space, while the draft
     * may have several spaces or a tab between them, so the words are matched with any spacing, and the draft's own
     * spacing is kept. Every word is marked, so undoing "at 4pm" does not leave "4pm" to be read again.
     */
    private fun markedPlain(draft: String, phrase: String): String {
        val words = phrase.trim().split(SPACING)
        val found = Regex(words.joinToString(SPACING.pattern) { Regex.escape(it) }).find(draft) ?: return draft
        val marked = found.value.replace(WORD) { "\\" + it.value }
        return draft.replaceRange(found.range, marked)
    }

    private fun appended(draft: String, shared: String): String = when {
        shared.isBlank() -> draft
        draft.isBlank() -> shared
        else -> "${draft.trimEnd()} $shared"
    }

    private fun QuickAddUiState.withText(value: String) = copy(
        text = value,
        parsed = read(value, projects),
        error = null
    )

    private fun save() {
        val current = mutable.value
        if (current.saving) return
        val parsed = current.parsed
        mutable.update { it.copy(saving = true, error = null) }
        viewModelScope.launch {
            val project = current.effectiveProject()
            val result = outbox.createItem(
                NewItem(
                    title = parsed.title,
                    body = "",
                    isTask = current.isTask,
                    projectRef = project?.id,
                    projectName = project?.name,
                    tags = parsed.tags,
                    due = if (current.isTask) dueOf(parsed) else null,
                    priority = if (current.isTask) parsed.priority else null,
                    repeat = if (current.isTask) parsed.repeat else null
                )
            )
            mutable.update {
                when (result) {
                    is AppResult.Success -> it.copy(
                        saving = false,
                        saved = true,
                        savedOffline = !it.online,
                        added = AddedItem(
                            localRef = result.value,
                            title = parsed.title,
                            place = AddedPlace.of(current.isTask, project?.name, current.isTask && parsed.due != null),
                            offline = !it.online
                        )
                    )
                    is AppResult.Failure -> it.copy(saving = false, error = result.error)
                }
            }
        }
    }

    /** A typed day is the server's day, at midnight there unless a time was typed. */
    private fun dueOf(parsed: QuickAdd): String? = parsed.due?.let { PickDate.dueAt(it, clock().zone, parsed.dueTime) }
}

/** The project the item goes to: one typed as "project:" wins over the one picked, being the more specific choice. */
fun QuickAddUiState.effectiveProject(): ProjectSummary? =
    parsed.projectWord?.let { ProjectTree.match(it, projects) } ?: projects.firstOrNull { it.id == projectId }
