package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.domain.outbox.WaitReason
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProblemForTest {
    @Test
    fun `an item of a read-only source stops its action for the user`() {
        assertEquals(Problem.ReadOnly, problemFor(AppError.ReadOnlyItem, createStep = false))
    }

    @Test
    fun `a server error that does not go away by itself stops its action`() {
        listOf(500, 501, 505).forEach {
            assertEquals(Problem.ServerFailed(it), problemFor(AppError.ServerTrouble(it), createStep = true))
        }
    }

    @Test
    fun `a gateway, unavailable or timeout answer is retried in order`() {
        listOf(502, 503, 504).forEach { assertNull(problemFor(AppError.ServerTrouble(it), createStep = true)) }
    }

    @Test
    fun `only no connection, a slow or busy server, and the whole-queue pauses are retried`() {
        listOf(
            AppError.Offline,
            AppError.ServerNotAnswering,
            AppError.Unauthorized,
            AppError.RouteMissing,
            AppError.RateLimited(10)
        ).forEach { assertNull(it.toString(), problemFor(it, createStep = true)) }
    }

    @Test
    fun `a completion that waits on unfinished items stops for the user, with the count`() {
        assertEquals(Problem.Blocked(2), problemFor(AppError.Blocked(2), createStep = false))
    }

    @Test
    fun `an answer that sending again cannot change stops the action instead of holding the queue`() {
        mapOf(
            AppError.BadResponse("HTTP 405") to Problem.Unexpected("HTTP 405"),
            AppError.TooLarge(1024) to Problem.Unexpected("too large"),
            AppError.Unknown(IllegalStateException("x")) to Problem.Unexpected("IllegalStateException"),
            AppError.Cycle to Problem.Unexpected("cycle_detected"),
            AppError.AlreadyReviewed to Problem.Unexpected("already_reviewed")
        ).forEach { (error, problem) -> assertEquals(error.toString(), problem, problemFor(error, createStep = false)) }
    }

    @Test
    fun `the new problems and wait reasons survive being stored`() {
        listOf(Problem.Blocked(3), Problem.Unexpected("HTTP 405: gone")).forEach {
            assertEquals(it, Problem.decode(Problem.encode(it)))
        }
        WaitReason.entries.forEach { assertEquals(it, WaitReason.decode(it.encode())) }
        assertNull(Problem.decode(WaitReason.OFFLINE.encode()))
        assertNull(WaitReason.decode(Problem.encode(Problem.NotFound)))
    }

    @Test
    fun `a missing target is the project on the create and the item on a follow-up`() {
        assertEquals(Problem.ProjectGone, problemFor(AppError.NotFound, createStep = true))
        assertEquals(Problem.NotFound, problemFor(AppError.NotFound, createStep = false))
    }
}
