package app.notesmcp.android.di

/** Something to open by [id]: in [account] when a notification named one, else in the open account (a plain link). */
data class ToOpen(val id: String, val account: String? = null) {
    fun isFor(accountId: String): Boolean = account == null || account == accountId
}

/**
 * Words for the quick-add sheet: shared from another app, or a draft moved to [account] with its notes and kind.
 * Without an account they are for the one that is open.
 */
data class SharedDraft(
    val text: String,
    val details: String = "",
    val asTask: Boolean? = null,
    val account: String? = null
) {
    fun isFor(accountId: String): Boolean = account == null || account == accountId
}
