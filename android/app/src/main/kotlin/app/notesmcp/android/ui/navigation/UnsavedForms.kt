package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.setValue

/**
 * The open record forms holding typed values nobody saved, so a move that would drop one (a tab, Menu, another row, a
 * link) asks first. A form asks for its own Back and Cancel. Kept by route rather than by what is drawn: a form under
 * another page still counts.
 */
@Stable
internal class UnsavedForms(saved: List<String> = emptyList()) {
    private var forms by mutableStateOf(saved.toSet())

    /** The move waiting for the person's answer; null when nothing is asked. */
    var waiting by mutableStateOf<(() -> Unit)?>(null)
        private set

    /** The form at [route] says whether it holds typed values ([unsaved]). */
    fun mark(route: DetailRoute, unsaved: Boolean) {
        forms = if (unsaved) forms + route.encode() else forms - route.encode()
    }

    /** Runs [move], which turns the pages [from] into [to], unless it would close a form with typed values. */
    fun leave(from: List<DetailRoute>, to: List<DetailRoute>, move: () -> Unit) {
        val loses = from.withIndex().any { (at, route) -> route.encode() in forms && to.getOrNull(at) != route }
        if (loses) waiting = move else move()
    }

    /** Keep editing: the move is dropped. */
    fun stay() {
        waiting = null
    }

    /** Discard: the move goes ahead. */
    fun discard() {
        val move = waiting
        waiting = null
        move?.invoke()
    }

    companion object {
        val Saver: Saver<UnsavedForms, Any> = listSaver(save = { it.forms.toList() }, restore = { UnsavedForms(it) })
    }
}
