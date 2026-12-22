package app.notesmcp.android.domain.model

/** What the key may do. Decides which actions the app offers (spec 8.1). */
enum class KeyScope {
    READ,
    WRITE,
    ADMIN;

    fun allows(needed: KeyScope): Boolean = ordinal >= needed.ordinal

    companion object {
        fun parse(value: String?): KeyScope? = entries.firstOrNull { it.name.equals(value, ignoreCase = true) }
    }
}

/** A person key applies changes directly; an agent key's changes wait for review. */
enum class KeyKind {
    PERSON,
    AGENT;

    companion object {
        fun parse(value: String?): KeyKind? = entries.firstOrNull { it.name.equals(value, ignoreCase = true) }
    }
}

/** The signed-in identity. [scope], [kind] and [serverTimezone] are null when an older server does not say. */
data class Account(
    val serverUrl: String,
    val prefix: String,
    val displayName: String?,
    val scope: KeyScope?,
    val kind: KeyKind?,
    val serverTimezone: String?,
    /** How many days the server remembers a create's key, so a queued create can be resent inside that window. */
    val idempotencyDays: Int? = null,
    /** The server's own id, the same under every address that reaches it; null when the server does not say. */
    val instanceId: String? = null,
    /** How the server chose its zone: `setting`, `detected`, or `fallback` (UTC, its own zone not found). */
    val timezoneSource: String? = null
) {
    /** True only when both sides name the same server; an unknown id is never assumed to match. */
    fun isSameServerAs(other: Account): Boolean = instanceId != null && instanceId == other.instanceId

    /**
     * Whether [other] is another server: both ids known and different, or (an id unknown) another address that is
     * not proven the same server.
     */
    fun isOtherServerThan(other: Account): Boolean = when {
        instanceId != null && other.instanceId != null -> instanceId != other.instanceId
        else -> serverUrl != other.serverUrl
    }

    /** Unknown scope is treated as read-only until the server says otherwise, so the app never over-offers. */
    val canWrite: Boolean get() = scope?.allows(KeyScope.WRITE) == true

    /** Agent rules and Sources sync need an admin key (spec 8.1). */
    val canAdmin: Boolean get() = scope?.allows(KeyScope.ADMIN) == true

    val treatedAsAgent: Boolean get() = kind == null
}
