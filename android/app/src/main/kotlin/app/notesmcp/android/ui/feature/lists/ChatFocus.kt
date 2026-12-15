package app.notesmcp.android.ui.feature.lists

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import kotlinx.coroutines.delay

/**
 * Brings [postId] into view once, reading earlier pages until it is there (at most [FOCUS_PAGES] on its own, then
 * each page the person loads), and stops following the newest so a growing answer does not pull it away. Returns
 * the post while it is tinted.
 */
@Composable
internal fun focusedPost(
    postId: String?,
    state: AgentChatState,
    list: LazyListState,
    follow: ChatFollow,
    onEvent: (ChatEvent) -> Unit
): String? {
    var done by rememberSaveable(postId) { mutableStateOf(postId == null) }
    var pages by rememberSaveable(postId) { mutableIntStateOf(0) }
    var flashing by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(postId, state.posts.size, state.loadingEarlier) {
        if (done || postId == null) return@LaunchedEffect
        val index = state.posts.indexOfFirst { it.id == postId }
        when (focusStep(index, state.loadingEarlier, state.hasEarlier, pages)) {
            FocusStep.SCROLL -> {
                done = true
                follow.following = false
                list.scrollToItem((if (state.hasEarlier) 1 else 0) + index)
                flashing = postId
            }
            FocusStep.WAIT -> Unit
            FocusStep.AT_LIMIT -> {
                // Still wanted: stop at the top beside Earlier, and each page loaded by hand looks for it again.
                follow.following = false
                list.scrollToItem(0)
            }
            FocusStep.LOAD_EARLIER -> {
                pages++
                onEvent(ChatEvent.LoadEarlier)
            }
            FocusStep.GIVE_UP -> done = true
        }
    }
    LaunchedEffect(flashing) {
        if (flashing == null) return@LaunchedEffect
        delay(FLASH_MS)
        flashing = null
    }
    return flashing
}

/** The found post's tint, which fades so the eye lands on it without it staying marked. */
@Composable
internal fun FoundTint(on: Boolean, content: @Composable () -> Unit) {
    val tint by animateColorAsState(
        if (on) AppTheme.colors.accentSoft else Color.Transparent,
        Motion.feedback(Motion.SLOW),
        label = "found"
    )
    Box(Modifier.background(tint, Radii.control)) { content() }
}

internal enum class FocusStep { SCROLL, WAIT, LOAD_EARLIER, AT_LIMIT, GIVE_UP }

/** What reaching the focused post needs next, given where it is ([index], -1 when not loaded) and the pages read. */
internal fun focusStep(index: Int, loadingEarlier: Boolean, hasEarlier: Boolean, pages: Int): FocusStep = when {
    index >= 0 -> FocusStep.SCROLL
    loadingEarlier -> FocusStep.WAIT
    hasEarlier && pages < FOCUS_PAGES -> FocusStep.LOAD_EARLIER
    hasEarlier -> FocusStep.AT_LIMIT
    else -> FocusStep.GIVE_UP
}

private const val FOCUS_PAGES = 10
private const val FLASH_MS = 1600L
