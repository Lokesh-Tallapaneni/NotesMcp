package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * A saved note or task offered after "[[": the server sends its text to the agent with the message. [title] is the
 * title as it reads ("Roadmap" for "**Roadmap**"); the server finds the note by that, as it does for the web.
 */
data class NoteSuggestion(val title: String, val isTask: Boolean)

/** A [[link]] cannot carry | [ ] or a line break: "[[Plan|Q3]]" names "Plan" shown as "Q3", so they are not offered. */
internal fun linkable(title: String): Boolean = title.none { it == '|' || it == '[' || it == ']' || it == '\n' }

/** Saved notes and tasks whose title contains the text typed after "[[", at most [limit]. */
fun interface NoteSuggester {
    suspend fun titles(text: String, limit: Int): List<NoteSuggestion>
}

internal const val NOTE_SUGGESTIONS = 6

/** Looks up the title being typed after "[[" in a draft, dropping a lookup the next keystroke made stale. */
internal class DraftNotes(
    private val scope: CoroutineScope,
    private val notes: NoteSuggester,
    private val show: (List<NoteSuggestion>) -> Unit
) {
    private var search: Job? = null

    fun typed(draft: String) {
        search?.cancel()
        val query = linkQuery(draft)?.takeIf { it.isNotBlank() }
        if (query == null) {
            show(emptyList())
            return
        }
        search = scope.launch { show(notes.titles(query, NOTE_SUGGESTIONS).filter { linkable(it.title) }) }
    }
}

/** "Send a note or task", then one row a match; the web's [[ picker says the same. */
@Composable
internal fun NoteSuggestions(notes: List<NoteSuggestion>, onPick: (NoteSuggestion) -> Unit) {
    if (notes.isEmpty()) return
    AppText(
        stringResource(R.string.agents_chat_send_note),
        Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.xs).semantics { heading() },
        style = AppTheme.type.secondary,
        color = AppTheme.colors.ink3
    )
    notes.forEach { note ->
        Row(
            Modifier.fillMaxWidth()
                .heightIn(min = Sizes.touchTarget)
                .clickable { onPick(note) }
                .padding(horizontal = Spacing.lg, vertical = Spacing.xs),
            horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            AppText(note.title, Modifier.weight(1f), style = AppTheme.type.bodyStrong, maxLines = 1)
            val kind = if (note.isTask) R.string.agents_chat_kind_task else R.string.agents_chat_kind_note
            AppText(stringResource(kind), style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
        }
    }
}
