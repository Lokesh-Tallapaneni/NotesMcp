package app.notesmcp.android.core.connectivity

/** Told by the HTTP client what happened to each request, so connectivity reflects the server, not just the radio. */
interface RequestObserver {
    /** The server answered (any status below 500, including 4xx and 429). */
    fun onAnswered()

    /** No answer: timeout, refused connection, DNS failure. */
    fun onUnreachable()

    /** The server answered with 5xx. */
    fun onServerTrouble()

    object None : RequestObserver {
        override fun onAnswered() = Unit

        override fun onUnreachable() = Unit

        override fun onServerTrouble() = Unit
    }
}
