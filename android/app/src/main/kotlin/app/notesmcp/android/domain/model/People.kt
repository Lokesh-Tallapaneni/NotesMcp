package app.notesmcp.android.domain.model

/** Someone who can be assigned or mentioned in a project; [detail] tells two people of the same name apart. */
data class Person(val id: String, val name: String, val detail: String? = null)

/**
 * A project's people. [canAssign] is false where the source cannot assign anyone ([note] says why, such as a
 * Todoist project nobody shares); [canAdd] is true where the project keeps its own list, so a new name joins it.
 */
data class ProjectPeople(
    val people: List<Person> = emptyList(),
    val canAssign: Boolean = true,
    val canAdd: Boolean = false,
    val note: String? = null
)
