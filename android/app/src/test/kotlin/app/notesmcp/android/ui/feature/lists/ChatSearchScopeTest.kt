package app.notesmcp.android.ui.feature.lists

import androidx.compose.runtime.mutableStateOf
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.ChatSearchHit
import java.time.Instant
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Switching between Agents and Groups never leaves the other tab's messages or error to tap while it searches. */
@OptIn(ExperimentalCoroutinesApi::class)
class ChatSearchScopeTest {
    private val hit = ChatSearchHit("c1", "launch", false, "p1", "Planner", Instant.EPOCH, "deploy plan")
    private val state = ChatSearchState(mutableStateOf("deploy"))
    private val pending = CompletableDeferred<AppResult<List<ChatSearchHit>>>()

    private suspend fun found(text: String, within: String?): AppResult<List<ChatSearchHit>> =
        if (within == "agents") AppResult.Success(listOf(hit)) else pending.await()

    @Test
    fun `a new scope clears the old scope's messages while it searches`() = runTest {
        state.run("agents", ::found)
        assertEquals(listOf(hit), state.hits)
        val groups = launch { state.run("groups", ::found) }
        advanceUntilIdle()
        assertTrue(state.busy)
        assertNull(state.hits)
        pending.complete(AppResult.Success(emptyList()))
        groups.join()
    }

    @Test
    fun `a new scope clears the old scope's error while it searches`() = runTest {
        state.run("agents") { _, _ -> AppResult.Failure(AppError.ServerNotAnswering) }
        val groups = launch { state.run("groups", ::found) }
        advanceUntilIdle()
        assertNull(state.error)
        pending.complete(AppResult.Success(emptyList()))
        groups.join()
    }

    @Test
    fun `searching again in the same scope keeps the old messages dimmed until the answer`() = runTest {
        state.run("agents", ::found)
        state.query = "deploy plan"
        val again = launch { state.run("agents") { _, _ -> pending.await() } }
        advanceUntilIdle()
        assertTrue(state.busy)
        assertEquals(listOf(hit), state.hits)
        pending.complete(AppResult.Success(emptyList()))
        again.join()
    }
}
