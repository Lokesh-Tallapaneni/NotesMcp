package app.notesmcp.android.domain.address

/** The outcome of reading what the user typed into the server field. */
sealed interface AddressResult {
    /** [baseUrl] has no trailing slash and no API path; [isPlainHttp] is true for http:// addresses. */
    data class Valid(val baseUrl: String, val host: String, val isPlainHttp: Boolean) : AddressResult

    data class Invalid(val reason: Reason) : AddressResult

    enum class Reason { EMPTY, MALFORMED, PLAIN_HTTP_PUBLIC }
}

private val ADDRESS =
    Regex("""^(https?)://(\[[0-9a-fA-F:.]+]|[^/:?#\s]+)(?::(\d{1,5}))?(/[^?#\s]*)?$""", RegexOption.IGNORE_CASE)
private val API_SUFFIX = Regex("""/api(/v1)?/?$""", RegexOption.IGNORE_CASE)
private const val MAX_PORT = 65535
private const val DEFAULT_SCHEME = "https://"

private data class Parts(val scheme: String, val host: String, val port: String, val path: String)

/**
 * Reads the server address the user typed: adds https:// when no scheme is given, removes trailing slashes and a
 * pasted API suffix, and refuses plain http:// to anything that is not a private address (spec 5.2) unless
 * [allowInsecure] says the user accepted the risk for this server.
 */
object ServerAddress {
    fun parse(input: String, allowInsecure: Boolean = false): AddressResult {
        val trimmed = input.trim()
        if (trimmed.isEmpty()) return AddressResult.Invalid(AddressResult.Reason.EMPTY)
        val parts = split(if ("://" in trimmed) trimmed else DEFAULT_SCHEME + trimmed)
            ?: return AddressResult.Invalid(AddressResult.Reason.MALFORMED)
        val isHttp = parts.scheme.equals("http", ignoreCase = true)
        if (isHttp && !allowInsecure && !PrivateHosts.isPrivate(parts.host)) {
            return AddressResult.Invalid(AddressResult.Reason.PLAIN_HTTP_PUBLIC)
        }
        val authority = if (parts.port.isEmpty()) parts.host else "${parts.host}:${parts.port}"
        val path = parts.path.trimEnd('/').replace(API_SUFFIX, "").trimEnd('/')
        return AddressResult.Valid("${parts.scheme.lowercase()}://$authority$path", parts.host, isHttp)
    }

    private fun split(text: String): Parts? {
        val match = ADDRESS.matchEntire(text) ?: return null
        val (scheme, host, port) = match.destructured
        val path = match.groupValues[PATH_GROUP]
        return if (port.isNotEmpty() && port.toInt() !in 1..MAX_PORT) null else Parts(scheme, host, port, path)
    }

    private const val PATH_GROUP = 4
}

/**
 * Which hosts may be reached over plain http: localhost, private ranges, Tailscale (its addresses and *.ts.net
 * names), *.local names, and the IPv6 unique-local (fc00::/7) and link-local (fe80::/10) ranges.
 */
object PrivateHosts {
    private const val LOOPBACK_FIRST = 127
    private const val TEN = 10
    private const val SIXTEEN = 16
    private const val THIRTY_ONE = 31
    private const val ONE_NINETY_TWO = 192
    private const val ONE_SIXTY_EIGHT = 168
    private const val ONE_SEVENTY_TWO = 172
    private const val TAILSCALE_FIRST = 100
    private const val TAILSCALE_SECOND_LOW = 64
    private const val TAILSCALE_SECOND_HIGH = 127
    private const val OCTET_COUNT = 4
    private const val OCTET_MAX = 255
    private const val HEXTET_RADIX = 16
    private const val UNIQUE_LOCAL_MASK = 0xfe00
    private const val UNIQUE_LOCAL = 0xfc00
    private const val LINK_LOCAL_MASK = 0xffc0
    private const val LINK_LOCAL = 0xfe80

    fun isPrivate(host: String): Boolean {
        val name = host.lowercase()
        return name == "localhost" ||
            name == "[::1]" ||
            name.endsWith(".local") ||
            name.endsWith(".ts.net") ||
            isPrivateV4(name) ||
            isPrivateV6(name)
    }

    private fun isPrivateV6(host: String): Boolean {
        if (!host.startsWith("[") || !host.endsWith("]")) return false
        val first = host.substring(1, host.length - 1).substringBefore(':')
        val hextet = first.takeIf { it.isNotEmpty() }?.toIntOrNull(HEXTET_RADIX) ?: return false
        return hextet and UNIQUE_LOCAL_MASK == UNIQUE_LOCAL || hextet and LINK_LOCAL_MASK == LINK_LOCAL
    }

    private fun isPrivateV4(host: String): Boolean {
        val octets = host.split('.').map { it.toIntOrNull() }
        if (octets.size != OCTET_COUNT || octets.any { it == null || it !in 0..OCTET_MAX }) return false
        val (a, b) = octets[0]!! to octets[1]!!
        return a == LOOPBACK_FIRST ||
            a == TEN ||
            (a == ONE_SEVENTY_TWO && b in SIXTEEN..THIRTY_ONE) ||
            (a == ONE_NINETY_TWO && b == ONE_SIXTY_EIGHT) ||
            (a == TAILSCALE_FIRST && b in TAILSCALE_SECOND_LOW..TAILSCALE_SECOND_HIGH)
    }
}
