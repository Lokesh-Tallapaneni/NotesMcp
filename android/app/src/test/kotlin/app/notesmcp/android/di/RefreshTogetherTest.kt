package app.notesmcp.android.di

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RefreshTogetherTest {
    @Test
    fun everyReadStartsBeforeAnyHasFinished() = runTest {
        val started = mutableListOf<Int>()
        val allStarted = CompletableDeferred<Unit>()
        val reads = (1..4).map { n ->
            suspend {
                started += n
                if (started.size == 4) allStarted.complete(Unit)
                // One after another, the first read would wait here for ever.
                allStarted.await()
            }
        }
        refreshTogether(reads)
        assertEquals(listOf(1, 2, 3, 4), started)
    }

    @Test
    fun aFailingReadIsRethrown() = runTest {
        val failure = runCatching {
            refreshTogether(listOf({ }, { error("offline") }))
        }.exceptionOrNull()
        assertTrue(failure is IllegalStateException && failure.message == "offline")
    }
}
