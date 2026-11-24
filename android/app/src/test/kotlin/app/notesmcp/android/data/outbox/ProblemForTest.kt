package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.outbox.Problem
import java.io.IOException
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
    fun `no connection, an unknown failure, a rejected key and a rate limit are not the action's problem`() {
        listOf(
            AppError.Offline,
            AppError.Unknown(IOException("reset")),
            AppError.Unauthorized,
            AppError.RouteMissing,
            AppError.RateLimited(10)
        ).forEach { assertNull(it.toString(), problemFor(it, createStep = true)) }
    }

    @Test
    fun `a missing target is the project on the create and the item on a follow-up`() {
        assertEquals(Problem.ProjectGone, problemFor(AppError.NotFound, createStep = true))
        assertEquals(Problem.NotFound, problemFor(AppError.NotFound, createStep = false))
    }
}
