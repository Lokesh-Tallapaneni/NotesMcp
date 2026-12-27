package app.notesmcp.android.domain.link

import java.net.URI
import java.net.URISyntaxException
import java.net.URLDecoder

private const val SCHEME = "notesmcp"
private const val MAX_LINK = 4096
private const val MAX_ADDRESS = 2048
private val ROOT_PATHS = setOf(null, "", "/")
private val CONNECT_PARAMS = setOf("url", "key")
private val ITEM_ID = Regex("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
private val API_KEY = Regex("nmcp_[A-Za-z0-9._-]{1,200}")
private val ADDRESS = Regex("https?://[^\\s<>\"]+", RegexOption.IGNORE_CASE)

/**
 * A `notesmcp://` link the app opens (spec deep links): `item/<id>`, `chat/<id>` (a chat with agents, as its
 * notification carries), `run/<id>` (a run of an automation that waits for you), or `connect` with an optional `url`
 * and `key` to fill in. Links are untrusted input, so anything that is not exactly one of these is refused (null).
 */
sealed interface DeepLink {
    data class Item(val id: String) : DeepLink

    /** Opens one chat with agents, as its notification does. */
    data class Chat(val id: String) : DeepLink

    /** Opens one run of an automation, as its notification does; it never starts it. */
    data class Run(val id: String) : DeepLink

    /** Opens one of the main screens (`go/today`): what the launcher shortcuts and the widget use. */
    data class Go(val screen: String) : DeepLink

    /** Fills in the Connect screen; it never connects by itself. */
    data class Connect(val address: String?, val key: String?) : DeepLink {
        override fun toString(): String = "Connect(address=$address, key=${if (key == null) "none" else "set"})"
    }

    companion object {
        fun itemUri(id: String): String = "$SCHEME://item/$id"

        fun chatUri(id: String): String = "$SCHEME://chat/$id"

        fun runUri(id: String): String = "$SCHEME://run/$id"

        fun goUri(screen: String): String = "$SCHEME://go/$screen"

        /** The screens a link may open, all read-only views; Settings and Sources (changes, sign-out) are refused. */
        val SCREENS = setOf(
            "today", "inbox", "search", "upcoming", "tasks", "notes",
            "projects", "tags", "archive", "activity", "insights", "tree", "map"
        )

        fun parse(text: String?): DeepLink? {
            val uri = text?.takeIf { it.isNotBlank() && it.length <= MAX_LINK }?.let(::uriOrNull)
            if (uri == null || !isPlain(uri)) return null
            return when (uri.host) {
                "item" -> item(uri)
                "chat" -> plainId(uri)?.let(::Chat)
                "run" -> plainId(uri)?.let(::Run)
                "connect" -> connect(uri)
                "go" -> go(uri)
                else -> null
            }
        }

        private fun uriOrNull(text: String): URI? = try {
            URI(text)
        } catch (_: URISyntaxException) {
            null
        }

        /** Our scheme, hierarchical, and no user, port or fragment. */
        private fun isPlain(uri: URI): Boolean = !uri.isOpaque &&
            uri.scheme.equals(SCHEME, ignoreCase = true) &&
            uri.rawUserInfo == null &&
            uri.port == -1 &&
            uri.rawFragment == null

        private fun item(uri: URI): DeepLink? = plainId(uri)?.let(::Item)

        private fun plainId(uri: URI): String? =
            uri.rawPath?.removePrefix("/")?.takeIf { uri.rawQuery == null && ITEM_ID.matches(it) }

        private fun go(uri: URI): DeepLink? {
            val screen = uri.rawPath?.removePrefix("/")?.takeIf { uri.rawQuery == null && it in SCREENS }
            return screen?.let(::Go)
        }

        private fun connect(uri: URI): DeepLink? {
            val params = if (uri.rawPath in ROOT_PATHS) queryParams(uri.rawQuery) else null
            return params?.takeIf(::validConnect)?.let { Connect(it["url"], it["key"]) }
        }

        private fun validConnect(params: Map<String, String>): Boolean =
            params.keys.all { it in CONNECT_PARAMS } &&
                params["url"].let { it == null || (it.length <= MAX_ADDRESS && ADDRESS.matches(it)) } &&
                params["key"].let { it == null || API_KEY.matches(it) }

        /** Null when a name is missing or repeats, or a value cannot be decoded. */
        private fun queryParams(raw: String?): Map<String, String>? {
            if (raw.isNullOrEmpty()) return emptyMap()
            val parts = raw.split('&')
            val pairs = parts.mapNotNull { part ->
                val name = part.substringBefore('=', missingDelimiterValue = "")
                decoded(part.substringAfter('=', missingDelimiterValue = ""))?.takeIf { name.isNotEmpty() }
                    ?.let { name to it }
            }
            val whole = pairs.size == parts.size && pairs.map { it.first }.toSet().size == pairs.size
            return if (whole) pairs.toMap() else null
        }

        private fun decoded(text: String): String? = try {
            URLDecoder.decode(text, "UTF-8")
        } catch (_: IllegalArgumentException) {
            null
        }
    }
}
