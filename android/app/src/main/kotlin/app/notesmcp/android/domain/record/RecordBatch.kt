package app.notesmcp.android.domain.record

/** One change made to many records of a type at once; [wire] is the server's name for it. */
sealed interface RecordBatchAction {
    val wire: String

    /** [value] null clears the field on every record. */
    data class SetField(val field: String, val value: Any?) : RecordBatchAction {
        override val wire = "set_field"
    }

    data object Archive : RecordBatchAction {
        override val wire = "archive"
    }

    data object Restore : RecordBatchAction {
        override val wire = "restore"
    }

    data object Delete : RecordBatchAction {
        override val wire = "delete"
    }
}

/** Why one record was left as it was. */
data class RecordRefusal(val id: String, val message: String)

/** What a batch did: each changed record with what it had before, and each refused one with why. */
data class RecordBatchResult(val changed: Map<String, Map<String, Any?>>, val refused: List<RecordRefusal>) {
    val matched: Int get() = changed.size + refused.size
}

object RecordBatch {
    /**
     * The calls that put back what [action] changed: one per value the records had for a set field, a restore for
     * an archive (and the reverse); a delete asked first and has none.
     */
    fun undo(action: RecordBatchAction, result: RecordBatchResult): List<Pair<RecordBatchAction, List<String>>> =
        when (action) {
            is RecordBatchAction.SetField ->
                result.changed.entries
                    .groupBy({ it.value[action.field] }, { it.key })
                    .map { (before, ids) -> RecordBatchAction.SetField(action.field, before) to ids }
            RecordBatchAction.Archive -> flipped(result, wasArchived = false, RecordBatchAction.Restore)
            RecordBatchAction.Restore -> flipped(result, wasArchived = true, RecordBatchAction.Archive)
            RecordBatchAction.Delete -> emptyList()
        }

    private fun flipped(
        result: RecordBatchResult,
        wasArchived: Boolean,
        back: RecordBatchAction
    ): List<Pair<RecordBatchAction, List<String>>> {
        val ids = result.changed.filterValues { it[ARCHIVED] == wasArchived }.keys.toList()
        return if (ids.isEmpty()) emptyList() else listOf(back to ids)
    }

    private const val ARCHIVED = "archived"
}
