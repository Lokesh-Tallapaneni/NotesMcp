package app.notesmcp.android.core.accounts

import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json

/**
 * One account on this phone: where its files are ([id]), what the person chose for it, and the [colour] (1 to
 * [AccountList.MAX_ACCOUNTS]) that tells it from the others for as long as it is here.
 */
@Serializable
data class SavedAccount(val id: String, val name: String? = null, val muted: Boolean = false, val colour: Int = 1)

/**
 * The accounts on this phone in the order they were added, and which one is open. There is always one, signed in or
 * not. [adding] is an account whose Connect screen is open: it is no account until it connects.
 */
@Serializable
data class AccountList(
    val accounts: List<SavedAccount>,
    val openId: String = accounts.firstOrNull()?.id.orEmpty(),
    val adding: String? = null
) {
    val canAdd: Boolean get() = accounts.size < MAX_ACCOUNTS

    fun opening(id: String): AccountList = if (accounts.any { it.id == id }) copy(openId = id) else this

    fun startAdding(id: String): AccountList = if (canAdd) copy(adding = id) else this

    /** The account being added connected: it joins the others and opens. */
    fun added(): AccountList {
        val id = adding ?: return this
        val taken = accounts.map { it.colour }
        val colour = (1..MAX_ACCOUNTS).firstOrNull { it !in taken } ?: 1
        return AccountList(accounts + SavedAccount(id, colour = colour), openId = id)
    }

    fun stopAdding(): AccountList = copy(adding = null)

    /**
     * Without [id]; the one before it (else after it) opens when it was open. The last one stays, as new: its name and
     * mute were for the server signed out of. One account alone is never muted, as only several can be.
     */
    fun without(id: String): AccountList {
        val at = accounts.indexOfFirst { it.id == id }
        if (at < 0) return this
        if (accounts.size == 1) return changing(id) { SavedAccount(it.id, colour = it.colour) }
        val left = accounts.filterNot { it.id == id }.let { rest ->
            if (rest.size == 1) rest.map { it.copy(muted = false) } else rest
        }
        return copy(accounts = left, openId = if (openId == id) left[maxOf(at - 1, 0)].id else openId)
    }

    fun changing(id: String, change: (SavedAccount) -> SavedAccount): AccountList =
        copy(accounts = accounts.map { if (it.id == id) change(it) else it })

    fun encode(): String = Json.encodeToString(serializer(), this)

    companion object {
        /** Each account is checked in the background, so their number bounds that work. */
        const val MAX_ACCOUNTS = 5

        private val lenient = Json { ignoreUnknownKeys = true }

        /** What was saved, or the [first] account alone when nothing readable was. */
        fun decode(text: String?, first: String): AccountList {
            val read = try {
                text?.let { lenient.decodeFromString(serializer(), it) }
            } catch (_: SerializationException) {
                null
            } catch (_: IllegalArgumentException) {
                null
            }
            val usable = read?.takeIf { it.accounts.isNotEmpty() } ?: return AccountList(listOf(SavedAccount(first)))
            return if (usable.accounts.any { it.id == usable.openId }) {
                usable
            } else {
                usable.copy(openId = usable.accounts.first().id)
            }
        }
    }
}
