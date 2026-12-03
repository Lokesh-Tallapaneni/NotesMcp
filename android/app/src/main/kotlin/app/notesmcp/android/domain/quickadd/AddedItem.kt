package app.notesmcp.android.domain.quickadd

/** Where a captured item lands, as the web toast names it: its project, else Notes, else the Inbox, else nowhere. */
sealed interface AddedPlace {
    data class InProject(val name: String) : AddedPlace

    data object Notes : AddedPlace

    data object Inbox : AddedPlace

    data object Elsewhere : AddedPlace

    companion object {
        fun of(isTask: Boolean, projectName: String?, hasDue: Boolean): AddedPlace = when {
            projectName != null -> InProject(projectName)
            !isTask -> Notes
            !hasDue -> Inbox
            else -> Elsewhere
        }
    }
}

/** What the toast after a capture needs: the title, where it went, if it is still only on the phone, its ref. */
data class AddedItem(val localRef: String, val title: String, val place: AddedPlace, val offline: Boolean)
