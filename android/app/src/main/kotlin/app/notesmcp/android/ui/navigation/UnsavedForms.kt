package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.setValue

/**
 * A move to the pages [pages]: with it the main screen to show, the ids of the list the page came from and text for
 * the screen, each null when it stays as it is. Plain values, so a move waiting for an answer can be saved.
 */
internal data class PageMove(
    val pages: List<DetailRoute>,
    val destination: Destination? = null,
    val opened: String? = null,
    val text: String? = null
) {
    /**
     * Where Back on Search goes once this move is made from [here]: [here] when a link opened the search, nowhere
     * in particular after a move to another main screen, and still [before] while the main screen stays.
     */
    fun backFromSearch(here: PageMove, before: PageMove?): PageMove? = when {
        destination == null -> before
        destination == Destination.SEARCH && text != null -> here
        else -> null
    }

    companion object {
        val Saver: Saver<PageMove?, Any> = listSaver(
            save = { move -> move?.let(::saved).orEmpty() },
            restore = ::restored
        )

        fun saved(move: PageMove): List<String?> =
            arrayListOf(BackStack.encode(move.pages), move.destination?.name, move.opened, move.text)

        fun restored(saved: List<String?>) = PageMove(
            pages = BackStack.decode(saved[0].orEmpty()),
            destination = saved[1]?.let(Destination::valueOf),
            opened = saved[2],
            text = saved[SAVED_TEXT]
        )

        private const val SAVED_TEXT = 3
    }
}

/**
 * The open record forms holding typed values nobody saved, so a move that would drop one (a tab, Menu, another row, a
 * link) asks first. A form asks for its own Back and Cancel. Kept by route rather than by what is drawn: a form under
 * another page still counts.
 */
@Stable
internal class UnsavedForms(saved: List<String> = emptyList(), asked: PageMove? = null) {
    private var forms by mutableStateOf(saved.toSet())

    /** The move waiting for the person's answer; null when nothing is asked. */
    var waiting by mutableStateOf(asked)
        private set

    /** The form at [route] says whether it holds typed values ([unsaved]). */
    fun mark(route: DetailRoute, unsaved: Boolean) {
        forms = if (unsaved) forms + route.encode() else forms - route.encode()
    }

    /** Makes [move] from the pages [from] with [go], unless it would close a form with typed values. */
    fun leave(from: List<DetailRoute>, move: PageMove, go: (PageMove) -> Unit) {
        val loses = from.withIndex().any { (at, route) ->
            route.encode() in forms && move.pages.getOrNull(at) != route
        }
        if (loses) waiting = move else go(move)
    }

    /** Keep editing: the move is dropped. */
    fun stay() {
        waiting = null
    }

    /** Discard: the move goes ahead. */
    fun discard(go: (PageMove) -> Unit) {
        val move = waiting
        waiting = null
        move?.let(go)
    }

    companion object {
        val Saver: Saver<UnsavedForms, Any> = listSaver(
            save = { listOf(ArrayList(it.forms), it.waiting?.let(PageMove::saved)) },
            restore = { (forms, asked) ->
                UnsavedForms(texts(forms).filterNotNull(), asked?.let { PageMove.restored(texts(it)) })
            }
        )

        private fun texts(saved: Any?): List<String?> = (saved as List<*>).map { it as String? }
    }
}
