package app.notesmcp.android.data.reminder

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import app.notesmcp.android.domain.reminder.ChatAlert
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** An ask notification offers Deny and Allow, each only after the phone is unlocked; other notices offer none. */
@RunWith(AndroidJUnit4::class)
class AgentAskActionsTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext

    @Test
    fun anAskOffersDenyAndAllowBehindTheLock() {
        val ask = ChatAlert("chat:a:ask@1", "direct:a", "Planner", 0, "Planner", "Run npm test", askId = "k1")
        val actions = askAnswers(context, NoticeFrom("main"), ask)
        assertEquals(listOf("Deny", "Allow"), actions.map { it.title.toString() })
        assertTrue(actions.all { it.isAuthenticationRequired })
    }

    @Test
    fun anAnswerOffersNoButtons() {
        val answer = ChatAlert("chat:a:answer:m1", "direct:a", "Planner", 0, "Planner", "Done")
        assertTrue(askAnswers(context, NoticeFrom("main"), answer).isEmpty())
    }
}
