package app.notesmcp.android.ui.feature.lists

import org.junit.Assert.assertEquals
import org.junit.Test

/** A search result in a chat is reached by reading earlier pages, a few on its own and the rest when asked. */
class ChatFocusTest {
    @Test
    fun aLoadedPostIsScrolledTo() = assertEquals(FocusStep.SCROLL, focusStep(4, false, true, 3))

    @Test
    fun earlierPagesAreReadOneAtATimeUpToTheLimit() {
        assertEquals(FocusStep.LOAD_EARLIER, focusStep(-1, false, true, 0))
        assertEquals(FocusStep.WAIT, focusStep(-1, true, true, 1))
    }

    @Test
    fun atThePageLimitThePostStaysWantedForEarlierPagesLoadedByHand() =
        assertEquals(FocusStep.AT_LIMIT, focusStep(-1, false, true, 10))

    @Test
    fun aPostThatIsNotInTheWholeChatIsGivenUp() = assertEquals(FocusStep.GIVE_UP, focusStep(-1, false, false, 2))
}
