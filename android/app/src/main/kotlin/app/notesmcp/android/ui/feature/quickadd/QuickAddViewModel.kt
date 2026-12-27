package app.notesmcp.android.ui.feature.quickadd

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.domain.edit.PickDate
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.domain.quickadd.QuickAdd
import app.notesmcp.android.domain.quickadd.QuickAddParser
import app.notesmcp.android.domain.quickadd.Recognised
import app.notesmcp.android.ui.feature.item.ClockContext
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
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
    val openedAs: Boolean? = null,
    /** The notes under Add details, saved as the item's body. */
    val details: String = "",
    /** Items added from this sheet so far; each one is named in a toast, also with Add another. */
    val addedCount: Int = 0,
    /** The server's tags, most used first, offered in the Tag sheet. */
    val knownTags: List<TagSummary> = emptyList()
) {
    /** Closed without saving while words or notes are typed: the next open shows them again. */
    val keepsDraft: Boolean get() = !saved && (text.isNotBlank() || details.isNotBlank())
}

sealed interface QuickAddEvent {
    data class TextChanged(val text: String) : QuickAddEvent

    data class TypeChanged(val isTask: Boolean) : QuickAddEvent

    /** Opened from a screen listing [asTask]'s kind, or from the page of [projectId]; taken once per draft. */
    data class Opened(val asTask: Boolean?, val projectId: String? = null) : QuickAddEvent

    data class ProjectChosen(val id: String?) : QuickAddEvent

    /** Text shared from another app, or a draft and its notes from another account: goes after anything typed. */
    data class Shared(val text: String, val details: String = "") : QuickAddEvent

    /** Takes a recognised word back out so it stays in the title (tapping its highlight). */
    data class Unrecognise(val word: String) : QuickAddEvent

    /** A due date picked with the Date button (an ISO timestamp; null clears it), written into the line as words. */
    data class SetDue(val at: String?) : QuickAddEvent

    /** A priority picked with its button (null clears it), written into the line as "!high". */
    data class SetPriority(val priority: Priority?) : QuickAddEvent

    /** A tag picked or typed in the Tag sheet, written into the line as "#name". */
    data class AddTag(val name: String) : QuickAddEvent

    data class DetailsChanged(val text: String) : QuickAddEvent

    data object Save : QuickAddEvent

    /** Saves and keeps the sheet open, with an empty line for the next item. */
    data object SaveAndAddAnother : QuickAddEvent
}

private const val SAVED_TEXT = "text"
private const val SAVED_IS_TASK = "isTask"
private const val SAVED_PROJECT = "projectId"
private const val SAVED_OPENED_AS = "openedAs"
private const val SAVED_DETAILS = "details"
private val TAG_NAME_DROP = Regex("[^\\p{L}\\p{N}_-]")
private val CLOCK = DateTimeFormatter.ofPattern("HH:mm")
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
                details = savedState.get<String>(SAVED_DETAILS).orEmpty(),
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
                savedState[SAVED_DETAILS] = it.details
            }
        }
    }

    /** Now and the server's zone, for the Date sheet's coming days. */
    fun now(): ClockContext = clock()

    /** The tags to suggest, once they are known. */
    fun setTags(tags: List<TagSummary>) {
        mutable.update { it.copy(knownTags = tags) }
    }

    /** The projects to choose from, once they are known. */
    fun setProjects(projects: List<ProjectSummary>) {
        // A "project:" word typed before the list arrived is read again against it.
        mutable.update { it.copy(projects = projects, parsed = read(it.text, projects)) }
    }

    fun onEvent(event: QuickAddEvent) {
        when (event) {
            is QuickAddEvent.TextChanged -> mutable.update { it.withText(event.text) }
            is QuickAddEvent.Shared -> mutable.update {
                it.withText(appended(it.text, event.text)).copy(details = event.details.ifBlank { it.details })
            }
            is QuickAddEvent.TypeChanged -> mutable.update { it.copy(isTask = event.isTask) }
            is QuickAddEvent.Opened -> opened(event.asTask, event.projectId)
            is QuickAddEvent.ProjectChosen -> mutable.update { it.copy(projectId = event.id) }
            is QuickAddEvent.Unrecognise -> mutable.update { it.withText(markedPlain(it.text, event.word)) }
            is QuickAddEvent.SetDue -> picked(Recognised.Kind.DUE, dueWords(event.at))
            is QuickAddEvent.SetPriority -> picked(Recognised.Kind.PRIORITY, event.priority?.let(::priorityWord))
            is QuickAddEvent.AddTag -> tagWord(event.name)?.let { word ->
                mutable.update { it.withText(appended(it.text, word)) }
            }
            is QuickAddEvent.DetailsChanged -> mutable.update { it.copy(details = event.text) }
            QuickAddEvent.Save -> save(another = false)
            QuickAddEvent.SaveAndAddAnother -> save(another = true)
        }
    }

    // A rebuilt screen sends Opened again; the draft already took its kind, which the user may have changed since.
    private fun opened(asTask: Boolean?, projectId: String?) {
        if (savedState.contains(SAVED_OPENED_AS)) return
        savedState[SAVED_OPENED_AS] = asTask
        if (asTask != null) mutable.update { it.copy(openedAs = asTask, isTask = asTask) }
        if (projectId != null) mutable.update { it.copy(projectId = projectId) }
    }

    /**
     * [draft] with the recognised [phrase] marked plain. The chip joins its words with one space, while the draft
     * may have several spaces or a tab between them, so the words are matched with any spacing, and the draft's own
     * spacing is kept. Every word is marked, so undoing "at 4pm" does not leave "4pm" to be read again.
     */
    private fun markedPlain(draft: String, phrase: String): String {
        val found = phraseIn(draft, phrase) ?: return draft
        val marked = found.value.replace(WORD) { "\\" + it.value }
        return draft.replaceRange(found.range, marked)
    }

    /** [phrase] in [draft] whatever spacing the draft has between its words. */
    private fun phraseIn(draft: String, phrase: String): MatchResult? {
        val words = phrase.trim().split(SPACING)
        return Regex(words.joinToString(SPACING.pattern) { Regex.escape(it) }).find(draft)
    }

    /** A button's pick of [kind]: what was typed for it gives way to [words] (none clears it). */
    private fun picked(kind: Recognised.Kind, words: String?) {
        mutable.update { it.withText(replaced(it, kind, words)) }
    }

    private fun priorityWord(priority: Priority): String = "!" + priority.name.lowercase()

    /** The draft with every word read as [kind] taken out, and [words] (if any) added at the end. */
    private fun replaced(state: QuickAddUiState, kind: Recognised.Kind, words: String?): String {
        val kept = state.parsed.recognised.filter { it.kind == kind }.fold(state.text) { draft, word ->
            phraseIn(draft, word.text)?.let { draft.removeRange(it.range) } ?: draft
        }.replace(SPACING, " ").trim()
        return if (words == null) kept else appended(kept, words)
    }

    /** A picked due as words the line reads back: the day as an ISO date, and its time when not midnight. */
    private fun dueWords(at: String?): String? = at?.let {
        val local = OffsetDateTime.parse(it).atZoneSameInstant(clock().zone)
        val time = local.toLocalTime().takeIf { t -> t != LocalTime.MIDNIGHT }?.let { t -> " " + CLOCK.format(t) }
        local.toLocalDate().toString() + time.orEmpty()
    }

    /** "#big bills" as the word "#big-bills"; null when nothing usable is left. */
    private fun tagWord(name: String): String? =
        name.trim().removePrefix("#").trim().replace(SPACING, "-").replace(TAG_NAME_DROP, "")
            .takeIf { it.isNotEmpty() }?.let { "#$it" }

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

    private fun save(another: Boolean) {
        val current = mutable.value
        if (current.saving) return
        val parsed = current.parsed
        mutable.update { it.copy(saving = true, error = null) }
        viewModelScope.launch {
            val project = current.effectiveProject()
            val result = outbox.createItem(
                NewItem(
                    title = parsed.title,
                    body = current.details.trim(),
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
                    is AppResult.Success -> it.afterSave(
                        AddedItem(
                            localRef = result.value,
                            title = parsed.title,
                            place = AddedPlace.of(current.isTask, project?.name, current.isTask && parsed.due != null),
                            offline = !it.online
                        ),
                        another
                    )
                    is AppResult.Failure -> it.copy(saving = false, error = result.error)
                }
            }
        }
    }

    /** Add another keeps the kind and project for the next item; its words and notes start empty. */
    private fun QuickAddUiState.afterSave(added: AddedItem, another: Boolean): QuickAddUiState {
        val next = copy(saving = false, added = added, addedCount = addedCount + 1)
        return if (another) next.copy(details = "").withText("") else next.copy(saved = true, savedOffline = !online)
    }

    /** A typed day is the server's day, at midnight there unless a time was typed. */
    private fun dueOf(parsed: QuickAdd): String? = parsed.due?.let { PickDate.dueAt(it, clock().zone, parsed.dueTime) }
}

/** The project the item goes to: one typed as "project:" wins over the one picked, being the more specific choice. */
fun QuickAddUiState.effectiveProject(): ProjectSummary? =
    parsed.projectWord?.let { ProjectTree.match(it, projects) } ?: projects.firstOrNull { it.id == projectId }

private const val MAX_TAG_SUGGESTIONS = 8

/** Known tags matching [typed], most used first, leaving out those already on the line. */
fun tagSuggestions(known: List<TagSummary>, typed: String, taken: List<String>): List<String> {
    val text = typed.trim().removePrefix("#").lowercase()
    return known.asSequence()
        .filter { it.name !in taken && it.name.lowercase().contains(text) }
        .sortedByDescending { it.itemCount }
        .map { it.name }
        .take(MAX_TAG_SUGGESTIONS)
        .toList()
}
