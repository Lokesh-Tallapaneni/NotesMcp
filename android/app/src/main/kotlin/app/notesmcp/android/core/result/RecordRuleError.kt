package app.notesmcp.android.core.result

/** One rule a record write broke, as the server lists it: where, which rule, what it expected and what it got. */
data class RecordRuleError(
    val path: String,
    val rule: String,
    val expected: String?,
    val received: String?,
    val options: List<String>
)
