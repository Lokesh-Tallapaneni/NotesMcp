package app.notesmcp.android.ui.feature.connect

import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.domain.address.AddressResult

enum class StepStatus { PENDING, RUNNING, DONE, FAILED }

data class StepState(val step: ConnectStep, val status: StepStatus)

/** What the Connect screen shows: the two fields, the four test steps and the reason it stopped, if it did. */
data class ConnectUiState(
    val address: String = "",
    val key: String = "",
    val keyVisible: Boolean = false,
    val steps: List<StepState> = ConnectStep.entries.map { StepState(it, StepStatus.PENDING) },
    val working: Boolean = false,
    val failure: ConnectFailure? = null,
    val addressMissing: Boolean = false,
    val keyMissing: Boolean = false,
    val allowInsecure: Boolean = false,
    /** Unsent actions that connecting to this address would wipe; non-null while the user is asked to agree. */
    val confirmDiscard: Int? = null
) {
    /** The "accept the risk" switch only appears after plain http to a public address was refused. */
    val offerInsecureOverride: Boolean
        get() = (failure as? ConnectFailure.BadAddress)?.reason ==
            AddressResult.Reason.PLAIN_HTTP_PUBLIC

    val showSteps: Boolean get() = working || steps.any { it.status != StepStatus.PENDING }
}

sealed interface ConnectUiEvent {
    data class AddressChanged(val value: String) : ConnectUiEvent

    data class KeyChanged(val value: String) : ConnectUiEvent

    data object ToggleKeyVisible : ConnectUiEvent

    data class AllowInsecureChanged(val value: Boolean) : ConnectUiEvent

    data object Submit : ConnectUiEvent

    /** A `notesmcp://connect` link fills in what it carries; the user still taps Connect. */
    data class Prefill(val address: String?, val key: String?) : ConnectUiEvent {
        override fun toString(): String = "Prefill(address=$address, key=${if (key == null) "none" else "set"})"
    }

    /** The user agreed to lose the unsent actions; connect again and wipe. */
    data object ConfirmDiscard : ConnectUiEvent

    data object CancelDiscard : ConnectUiEvent
}
