package app.notesmcp.android.domain.model

/** The record types of every project that has some. */
data class RecordsOverview(val projects: List<RecordProject>)

data class RecordProject(val id: String, val name: String, val types: List<RecordTypeSummary>)

data class RecordTypeSummary(
    val name: String,
    val purpose: String,
    val records: Int,
    val violations: Int,
    val pointsTo: List<String>,
    /** A type in report mode accepts a write that breaks a rule and lists it instead of refusing. */
    val reportsOnly: Boolean
)

/** One page of a type's records; [next] is the cursor for the page after it, null on the last. */
data class RecordRows(val total: Int, val rows: List<RecordRow>, val next: String?) {
    val hasMore: Boolean get() = next != null
}

data class RecordRow(val id: String, val title: String, val cells: List<RecordCell>)

data class RecordCell(val name: String, val text: String)

data class RecordDetail(
    val id: String,
    val title: String,
    val projectId: String,
    val projectName: String,
    val typeName: String,
    val fields: List<RecordCell>,
    val references: List<RecordReference>,
    val referencedBy: List<RecordReferrers>,
    val links: List<RecordLinkedItem>,
    val violations: List<RecordViolation>,
    val definition: RecordTypeDefinition,
    /** The stored values as plain Kotlin values, the starting point of an edit form. */
    val values: Map<String, Any?>,
    /** The records each reference field points at, by field name. */
    val picked: Map<String, List<RecordRef>>,
    /** When it last changed; an edit sends it so a change made elsewhere meanwhile is not overwritten. */
    val updatedAt: String? = null
)

/** What the toast after the form says: which type, which record, and whether it was changed or added. */
data class RecordNotice(val typeName: String, val title: String, val edited: Boolean)

/** What a record write stored. */
data class RecordSaved(val id: String, val title: String, val created: Boolean)

/** A record that one of this record's reference fields points at. */
data class RecordReference(
    val field: String,
    val id: String,
    val title: String,
    val typeName: String,
    val archived: Boolean = false
)

data class RecordReferrers(val typeName: String, val field: String, val count: Int, val items: List<RecordRef>)

data class RecordRef(val id: String, val title: String)

data class RecordLinkedItem(val itemId: String, val title: String, val linkType: String)

data class RecordViolation(val path: String, val rule: String)

data class RecordHit(
    val id: String,
    val title: String,
    val typeName: String,
    val projectId: String,
    val projectName: String
)

/** A page of records a search found, how many match in all, and [nextCursor] for the next page (null on the last). */
data class RecordMatches(val hits: List<RecordHit>, val total: Int, val nextCursor: String? = null)
