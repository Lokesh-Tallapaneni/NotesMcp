package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope

/** The steps of the connection test, shown one by one on the Connect screen (spec 5.1). */
enum class ConnectStep { REACHABLE, KEY, IDENTITY, REQUIREMENTS }

/** Why connecting stopped, in terms the screen can word. */
sealed interface ConnectFailure {
    data class BadAddress(val reason: AddressResult.Reason) : ConnectFailure

    data object Unreachable : ConnectFailure

    /** The address answered the connection but not the request in time. */
    data object NotAnswering : ConnectFailure

    data object NotNotesMcp : ConnectFailure

    data object KeyRejected : ConnectFailure

    /** The password or the sign-in code was wrong; the server does not say which. */
    data object SignInRefused : ConnectFailure

    /** The server has no sign-in password or no sign-in codes, so a password cannot make a key. */
    data object SignInNotSetUp : ConnectFailure

    data object AgentKey : ConnectFailure

    /** Signing in again reached the server of another account on this phone; nothing was changed. */
    data object AlreadyHere : ConnectFailure

    data class RateLimited(val seconds: Long) : ConnectFailure

    data object ServerTrouble : ConnectFailure

    data object Unknown : ConnectFailure
}

/** Told when each step of the test finishes, so the screen can tick it off. */
fun interface ConnectProgress {
    fun onStepDone(step: ConnectStep)
}

/** What the server told us about the key. Fields are null when an older server does not report them. */
data class ConnectedIdentity(
    val prefix: String,
    val displayName: String?,
    val scope: KeyScope?,
    val kind: KeyKind?,
    val serverTimezone: String?,
    val idempotencyDays: Int? = null,
    val instanceId: String? = null,
    val timezoneSource: String? = null
)

sealed interface ConnectionTestResult {
    data class Passed(val identity: ConnectedIdentity) : ConnectionTestResult

    data class Stopped(val failure: ConnectFailure) : ConnectionTestResult
}

/**
 * The four-step test: the server answers, the key is accepted by a NotesMCP server, who the key is, and
 * whether it is the right kind. Each step runs only if the one before passed.
 */
class ConnectionTest(private val api: NotesApi) {
    suspend fun run(progress: ConnectProgress): ConnectionTestResult {
        val passed = when (val probe = checkServerAndKey(progress)) {
            is Probe.Stopped -> return probe.result
            is Probe.Passed -> probe
        }
        val who = when (val result = api.whoami()) {
            is AppResult.Failure -> return stopped(result.error)
            is AppResult.Success -> result.value
        }
        val scope = KeyScope.parse(who.scope) ?: scopeFromConnectedKeys(who.prefix)
        progress.onStepDone(ConnectStep.IDENTITY)
        val kind = KeyKind.parse(who.kind)
        if (kind == KeyKind.AGENT) return ConnectionTestResult.Stopped(ConnectFailure.AgentKey)
        progress.onStepDone(ConnectStep.REQUIREMENTS)
        val counts = (api.navCounts() as? AppResult.Success)?.value
        return ConnectionTestResult.Passed(
            ConnectedIdentity(
                who.prefix,
                who.displayName,
                scope,
                kind,
                counts?.timezone,
                passed.idempotencyDays,
                passed.instanceId,
                counts?.timezoneSource
            )
        )
    }

    /** Steps 1 and 2. Returns why it stopped, or null when both passed. */
    private suspend fun checkServerAndKey(progress: ConnectProgress): Probe {
        val reachable = api.health()
        reachable.stopOnFailure()?.let { return Probe.Stopped(it) }
        progress.onStepDone(ConnectStep.REACHABLE)
        val health = api.apiHealth()
        health.stopOnFailure()?.let { return Probe.Stopped(it) }
        progress.onStepDone(ConnectStep.KEY)
        return Probe.Passed(
            (health as? AppResult.Success)?.value?.idempotencyTtlDays,
            (reachable as? AppResult.Success)?.value?.instanceId
        )
    }

    private sealed interface Probe {
        data class Stopped(val result: ConnectionTestResult.Stopped) : Probe

        data class Passed(val idempotencyDays: Int?, val instanceId: String?) : Probe
    }

    /** Older servers: the connected-keys list has the scope, matched by prefix. Unknown stays null. */
    private suspend fun scopeFromConnectedKeys(prefix: String): KeyScope? =
        (api.connectedKeys() as? AppResult.Success)?.value?.keys
            ?.firstOrNull { it.prefix == prefix }
            ?.let { KeyScope.parse(it.scope) }

    private fun AppResult<*>.stopOnFailure(): ConnectionTestResult.Stopped? =
        (this as? AppResult.Failure)?.let { stopped(it.error) }

    private fun stopped(error: AppError) = ConnectionTestResult.Stopped(error.toConnectFailure())
}

/** A password sign-in's error: a refusal names the password or code, not the key. */
internal fun AppError.toSignInFailure(): ConnectFailure = when (this) {
    AppError.Unauthorized -> ConnectFailure.SignInRefused
    is AppError.Conflict -> ConnectFailure.SignInNotSetUp
    else -> toConnectFailure()
}

private fun AppError.toConnectFailure(): ConnectFailure = when (this) {
    AppError.Offline -> ConnectFailure.Unreachable
    AppError.ServerNotAnswering -> ConnectFailure.NotAnswering
    AppError.Unauthorized -> ConnectFailure.KeyRejected
    is AppError.RateLimited -> ConnectFailure.RateLimited(retryAfterSeconds)
    is AppError.ServerTrouble -> ConnectFailure.ServerTrouble
    AppError.RouteMissing, is AppError.BadResponse -> ConnectFailure.NotNotesMcp
    else -> ConnectFailure.Unknown
}
