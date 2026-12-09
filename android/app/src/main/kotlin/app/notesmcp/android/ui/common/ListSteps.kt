package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** Where an open page sits in the list it was opened from. */
data class ListPosition(val index: Int, val total: Int, val previous: String?, val next: String?)

/** The ids of the list an item or record page was opened from, in the order the list showed them. */
data class OpenedList(val ids: List<String>) {
    fun around(id: String): ListPosition? {
        val at = ids.indexOf(id)
        if (at < 0) return null
        return ListPosition(at + 1, ids.size, ids.getOrNull(at - 1), ids.getOrNull(at + 1))
    }

    /** Written one id per line, so it survives the process being recreated. */
    fun encode(): String = ids.joinToString("\n")

    companion object {
        /** The same cap as the web page keeps (NM.listContext). */
        const val MAX = 2000

        fun of(ids: List<String>): OpenedList = OpenedList(ids.distinct().take(MAX))

        fun decode(text: String): OpenedList = OpenedList(text.lines().filter { it.isNotEmpty() })
    }
}

/** What a list and a page opened from it share: the list names its rows as one opens, the page steps through them. */
class ListSteps(
    val opening: (List<String>) -> Unit,
    val position: (String) -> ListPosition?,
    val step: (String) -> Unit
)

val LocalListSteps = staticCompositionLocalOf<ListSteps?> { null }

/** [open] for a row of a list showing [ids] in this order: the page it opens can step through them. */
@Composable
fun openingFrom(ids: List<String>, open: (String) -> Unit): (String) -> Unit {
    val steps = LocalListSteps.current ?: return open
    return { id ->
        steps.opening(ids)
        open(id)
    }
}

/** "‹ 4 / 37 ›" for a page opened from a list; nothing for a page reached another way. */
@Composable
fun ListStepper(id: String) {
    val steps = LocalListSteps.current ?: return
    val at = steps.position(id) ?: return
    val previous = stringResource(R.string.list_previous)
    val next = stringResource(R.string.list_next)
    Row(verticalAlignment = Alignment.CenterVertically) {
        StepButton(R.drawable.ic_chevron_left, previous, at.previous, steps)
        AppText(
            stringResource(R.string.list_position, at.index, at.total),
            Modifier.widthIn(min = POSITION_MIN_WIDTH),
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink2,
            maxLines = 1,
            textAlign = TextAlign.Center
        )
        StepButton(R.drawable.ic_chevron_right, next, at.next, steps)
    }
}

@Composable
private fun StepButton(icon: Int, description: String, target: String?, steps: ListSteps) {
    TouchTarget(
        { target?.let(steps.step) },
        Modifier.semantics { contentDescription = description },
        enabled = target != null
    ) {
        val tint = if (target != null) AppTheme.colors.ink else AppTheme.colors.ink3
        AppIcon(icon, tint = tint, size = Spacing.xl)
    }
}

private val POSITION_MIN_WIDTH = 56.dp
