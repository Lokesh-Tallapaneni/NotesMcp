package app.notesmcp.android.core.dispatchers

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import org.junit.Assert.assertEquals
import org.junit.Test

class SingleFlightTest {
    @Test
    fun `a refresh asked for while one runs waits and then reads afresh, so the last stored answer is the newest`() =
        runTest {
            val flight = SingleFlight<Int>()
            var pages = 1
            val stored = mutableListOf<Int>()
            val gate = CompletableDeferred<Unit>()
            val first = async {
                flight.run {
                    val read = pages
                    gate.await()
                    stored += read
                    read
                }
            }
            yield()
            pages = 2
            val second = async {
                flight.run {
                    stored += pages
                    pages
                }
            }
            yield()
            gate.complete(Unit)
            assertEquals(1, first.await())
            assertEquals(2, second.await())
            assertEquals(listOf(1, 2), stored)
        }

    @Test
    fun `callers that asked before a run started share its answer instead of fetching again`() = runTest {
        val flight = SingleFlight<Int>()
        var fetches = 0
        val gate = CompletableDeferred<Unit>()
        val holder = async { flight.exclusive { gate.await() } }
        yield()
        val a = async { flight.run { ++fetches } }
        val b = async { flight.run { ++fetches } }
        yield()
        gate.complete(Unit)
        holder.await()
        assertEquals(1, a.await())
        assertEquals(1, b.await())
        assertEquals(1, fetches)
    }

    @Test
    fun `other work under the same lock never runs beside a refresh`() = runTest {
        val flight = SingleFlight<Int>()
        val order = mutableListOf<String>()
        val gate = CompletableDeferred<Unit>()
        val refresh = async {
            flight.run {
                order += "refresh start"
                gate.await()
                order += "refresh end"
                0
            }
        }
        yield()
        val more = async { flight.exclusive { order += "more" } }
        yield()
        gate.complete(Unit)
        refresh.await()
        more.await()
        assertEquals(listOf("refresh start", "refresh end", "more"), order)
    }
}
