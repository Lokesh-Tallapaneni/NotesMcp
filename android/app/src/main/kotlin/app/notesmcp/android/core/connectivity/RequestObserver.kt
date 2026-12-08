package app.notesmcp.android.core.connectivity

/** Told by the HTTP client what happened to each request, so connectivity reflects the server, not just the radio. */
interface RequestObserver {
    /** The server answered (any status below 500, including 4xx and 429). */
    fun onAnswered()

    /** No answer: refused connection, DNS failure, no route. */
    fun onUnreachable()

    /** The request reached out but no answer came in time: the server is slow or stuck. */
    fun onNoAnswer()

    /** The server answered with 5xx. */
    fun onServerTrouble()

    object None : RequestObserver {
        override fun onAnswered() = Unit

        override fun onUnreachable() = Unit

        override fun onNoAnswer() = Unit

        override fun onServerTrouble() = Unit
    }
}
