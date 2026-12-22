package app.notesmcp.android.domain.model

/** What New agent offers: the runtimes, whether full access may be given here, and folders agents use. */
data class NewAgentForm(
    val runtimes: List<RuntimeChoice>,
    val fullHere: Boolean,
    val workdirs: List<String>,
    val workdirExample: String
)

/** A runtime the server can start; one that is not installed says why. */
data class RuntimeChoice(
    val runtime: String,
    val label: String,
    val available: Boolean,
    val reason: String?,
    /** The permission modes its agents may have, by the server's names ("read-only", "edit", "ask", "full"). */
    val modes: List<String>
)

/** A new agent as the person filled it in. */
data class NewAgent(
    val name: String,
    val role: String?,
    val runtime: String,
    val workdir: String,
    val mode: String,
    val model: String?
)
