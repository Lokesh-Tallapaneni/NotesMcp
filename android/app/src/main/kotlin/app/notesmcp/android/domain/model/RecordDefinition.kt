package app.notesmcp.android.domain.model

/** The kinds of field a record type can declare; the phone draws one input per kind. */
enum class RecordFieldKind {
    TEXT,
    NUMBER,
    BOOLEAN,
    DATE,
    DATETIME,
    URL,
    EMAIL,
    MONEY,
    PERCENT,
    ENUM,
    LIST,
    OBJECT,
    REFERENCE
}

/** One field of a record type, exactly as the server declares it; the phone adds no rules of its own. */
data class RecordFieldDef(
    val name: String,
    val kind: RecordFieldKind,
    val required: Boolean = false,
    val long: Boolean = false,
    val many: Boolean = false,
    val options: List<String> = emptyList(),
    val item: RecordFieldDef? = null,
    val fields: List<RecordFieldDef> = emptyList(),
    val targetType: String? = null,
    /** A money field's one currency, or null when each value names its own. */
    val currency: String? = null,
    /** The decimals a percent field shows. */
    val precision: Int? = null
) {
    /** A reference, or a list of references: the input is a record picker. */
    val picksRecords: Boolean get() = kind == RecordFieldKind.REFERENCE || item?.kind == RecordFieldKind.REFERENCE

    /** The picker takes several records (a list, or a reference declared `many`). */
    val picksMany: Boolean get() = kind == RecordFieldKind.LIST || many

    /** The type of record the picker searches. */
    val referenceTarget: String? get() = if (kind == RecordFieldKind.REFERENCE) targetType else item?.targetType
}

/**
 * A record type as the form and the list need it: its name, the fields to ask for in order, the fields the server
 * shows in a compact row (a saved record is named by the first of them it fills), the conditions each field can be
 * filtered by, and the fields its records can be sorted by.
 */
data class RecordTypeDefinition(
    val name: String,
    val fields: List<RecordFieldDef>,
    val shownFields: List<String>,
    val filterable: Map<String, List<String>> = emptyMap(),
    val sortable: List<String> = emptyList()
) {
    fun field(name: String): RecordFieldDef? = fields.firstOrNull { it.name == name }
}
