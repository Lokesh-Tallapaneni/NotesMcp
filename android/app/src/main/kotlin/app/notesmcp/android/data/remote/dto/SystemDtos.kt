package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** Public readiness answer; the Connect screen uses it to check the address before asking for a key. */
@Serializable
data class HealthDto(
    val status: String,
    val database: String = "",
    /** Stays the same for one server whatever address reaches it; absent on servers that do not report it. */
    @SerialName("instance_id") val instanceId: String? = null
)

/**
 * What the server knows about the key. [scope] and [kind] are absent on servers older than the key-kind
 * change, so the app treats null as "unknown" and never as an error.
 */
@Serializable
data class WhoamiDto(
    val prefix: String,
    @SerialName("display_name") val displayName: String? = null,
    val registered: Boolean = false,
    val scope: String? = null,
    val kind: String? = null
)

@Serializable
data class PhoneSignInRequestDto(val password: String, val code: String, val admin: Boolean)

/** The key a password sign-in made for this phone; [scope] is "write" or "admin". */
@Serializable
data class PhoneSignInDto(val key: String, val scope: String)

@Serializable
data class SourceDto(
    val name: String,
    val identity: String = "",
    @SerialName("assigned_to_me") val assignedToMe: Int = 0,
    @SerialName("last_sync_age_secs") val lastSyncAgeSecs: Long? = null,
    @SerialName("is_remote") val isRemote: Boolean = false,
    @SerialName("items_total") val itemsTotal: Int = 0,
    @SerialName("last_sync_at") val lastSyncAt: String? = null,
    /** `ok`, `stale`, `failing` or `not_configured`. */
    val state: String = "ok",
    val error: String? = null,
    /** How the server's provider registry names the source, so a new provider needs no app change. */
    val title: String = "",
    @SerialName("short_code") val shortCode: String = ""
)

@Serializable
data class SourceListDto(val sources: List<SourceDto>)

/** Error body for every non-429 failure: a machine code, a message and optional details. */
@Serializable
data class ErrorBodyDto(
    val code: String = "",
    val message: String = "",
    val details: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap()
)

/** The keyed health answer. Every field is required: a 200 without them is not a NotesMCP server. */
@Serializable
data class ApiHealthDto(
    val status: String,
    val database: String,
    val sources: kotlinx.serialization.json.JsonElement,
    @SerialName("not_configured") val notConfigured: kotlinx.serialization.json.JsonElement,
    /** How long the server remembers a create's idempotency key; absent on servers without it. */
    @SerialName("idempotency_ttl_days") val idempotencyTtlDays: Int? = null
)

/** One entry of the connected-keys list, used to learn scope on servers whose whoami lacks it. */
@Serializable
data class ConnectedKeyDto(val prefix: String, val label: String = "", val scope: String? = null)

@Serializable
data class ConnectedKeysDto(@SerialName("items") val keys: List<ConnectedKeyDto>)
