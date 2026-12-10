package app.notesmcp.android.domain.comment

/** Whose comment thread: an item's or a record's. */
data class CommentTarget(val kind: Kind, val id: String) {
    enum class Kind { ITEM, RECORD }

    companion object {
        fun item(id: String) = CommentTarget(Kind.ITEM, id)

        fun record(id: String) = CommentTarget(Kind.RECORD, id)
    }
}
