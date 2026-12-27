package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.Account

/** What an account is called: the name given to it, else its server's address without the `https://`. */
object AccountNames {
    fun of(name: String?, account: Account?): String = name ?: account?.let(::address).orEmpty()

    fun address(account: Account): String = account.serverUrl.substringAfter("://").trimEnd('/')
}
