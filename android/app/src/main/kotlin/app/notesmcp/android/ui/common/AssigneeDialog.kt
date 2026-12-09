package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.domain.format.Mentions
import app.notesmcp.android.domain.model.Person
import app.notesmcp.android.domain.model.ProjectPeople
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.MenuItem
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.util.Locale

/** A project's people by project id, saved for offline use; null where people cannot be read. */
val LocalProjectPeople = staticCompositionLocalOf<((String) -> Resource<ProjectPeople>)?> { null }

/** The longest assignee the server keeps. */
const val MAX_ASSIGNEE = 100

private const val SHOWN = 8

/** A project's people as far as known: [people] is null until an answer is saved; [failed] once a read failed. */
data class PeopleState(val people: ProjectPeople?, val failed: Boolean = false)

/** The people of [projectId] (refreshed once when shown); an item with no project lists nobody but takes a new name. */
@Composable
fun rememberProjectPeople(projectId: String?): PeopleState {
    if (projectId == null) return PeopleState(ProjectPeople(canAdd = true))
    val peopleFor = LocalProjectPeople.current ?: return PeopleState(null, failed = true)
    val resource = remember(projectId, peopleFor) { peopleFor(projectId) }
    val cached by remember(resource) { resource.observe() }.collectAsStateWithLifecycle(initialValue = null)
    var failed by remember(resource) { mutableStateOf(false) }
    LaunchedEffect(resource) { failed = resource.refresh() is AppResult.Failure }
    return PeopleState(cached?.value, failed)
}

/** What the picker offers for [typed]: the matching people, and "Add <name>" where the project takes new names. */
internal fun assigneeChoices(people: ProjectPeople, typed: String): Pair<List<Person>, String?> {
    val query = typed.trim().lowercase(Locale.ROOT)
    val shown = people.people.filter {
        query.isEmpty() ||
            it.name.lowercase(Locale.ROOT).contains(query) ||
            it.detail.orEmpty().lowercase(Locale.ROOT).contains(query)
    }.take(SHOWN)
    val exact = people.people.any { it.name.lowercase(Locale.ROOT) == query }
    val add = typed.trim().takeIf { people.canAdd && it.isNotEmpty() && !exact && it.length <= MAX_ASSIGNEE }
    return shown to add
}

/**
 * Picks the assignee from the item's project people. [current] is the assignee's name now (null: nobody);
 * [onSave] gets the chosen person's id (a local item: the name) or null for nobody.
 */
@Composable
fun AssigneeDialog(
    title: String,
    current: String?,
    projectId: String?,
    onSave: (String?) -> Unit,
    onDismiss: () -> Unit
) {
    val state = rememberProjectPeople(projectId)
    val people = state.people
    var text by rememberSaveable { mutableStateOf("") }
    AppDialog(title, onDismiss) {
        when {
            people == null && state.failed ->
                AppText(stringResource(R.string.assignee_people_failed), color = AppTheme.colors.ink3)
            people == null -> AppText(stringResource(R.string.assignee_people_loading), color = AppTheme.colors.ink3)
            !people.canAssign -> AppText(
                people.note ?: stringResource(R.string.assignee_cannot_assign),
                color = AppTheme.colors.ink3
            )
            else -> {
                AppTextField(
                    text,
                    { text = it },
                    label = stringResource(R.string.assignee_find),
                    placeholder = stringResource(R.string.item_assignee_nobody)
                )
                val (shown, add) = assigneeChoices(people, text)
                if (current != null) {
                    MenuItem(stringResource(R.string.item_assignee_nobody), null, { onSave(null) })
                }
                shown.forEach { person ->
                    MenuItem(
                        person.detail?.let { "${person.name} · $it" } ?: person.name,
                        null,
                        { onSave(person.id) },
                        selected = person.name == current
                    )
                }
                add?.let { name ->
                    MenuItem(stringResource(R.string.assignee_add, name), R.drawable.ic_plus, { onSave(name) })
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            AppButton(stringResource(R.string.action_cancel), onDismiss, style = ButtonStyle.QUIET)
        }
    }
}

/** People matching the `@name` typed at the end of [text]; tapping one writes the mention into the text. */
@Composable
fun MentionSuggestions(text: String, projectId: String?, onText: (String) -> Unit) {
    val trigger = Mentions.trailing(text) ?: return
    val people = rememberProjectPeople(projectId).people ?: return
    Mentions.matches(people.people, trigger.query).forEach { person ->
        MenuItem(
            "@" + (person.detail?.let { "${person.name} · $it" } ?: person.name),
            null,
            { onText(Mentions.insert(text, trigger, person)) }
        )
    }
}
