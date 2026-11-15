package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import java.io.IOException
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ErrorMapperTest {
    private fun map(status: Int, fixture: String, retryAfter: String? = null) =
        ErrorMapper.fromResponse(status, Fixtures.load(fixture), retryAfter)

    @Test
    fun `401 is unauthorized`() {
        assertEquals(AppError.Unauthorized, map(401, "error_401_invalid_key"))
        assertEquals(AppError.Unauthorized, map(401, "error_401_missing_key"))
    }

    @Test
    fun `scope 403 names the needed scope`() {
        assertEquals(AppError.Forbidden("write"), map(403, "error_403_scope"))
        assertEquals(AppError.Forbidden("admin"), map(403, "error_403_scope_admin_needed"))
    }

    @Test
    fun `rule 403 is a refusal not a scope problem`() {
        val error = map(403, "error_403_held_by_rule")
        assertTrue(error is AppError.Refused && error.code == "held_by_rule")
    }

    @Test
    fun `404 with not_found code is a missing item and without it a missing route`() {
        assertEquals(AppError.NotFound, map(404, "error_404_item"))
        assertEquals(AppError.RouteMissing, ErrorMapper.fromResponse(404, "{\"detail\":\"Not Found\"}", null))
    }

    @Test
    fun `409 keeps the server message`() {
        val error = map(409, "error_409_stale_edit")
        assertTrue(error is AppError.Conflict && error.message.contains("changed since you read it"))
    }

    @Test
    fun `422 carries field and reason`() {
        assertEquals(AppError.Validation("title", "must not be empty"), map(422, "error_422_validation"))
    }

    @Test
    fun `429 reads retry-after and falls back when it is missing`() {
        assertEquals(AppError.RateLimited(21), ErrorMapper.fromResponse(429, "Too Many Requests", "21"))
        assertEquals(AppError.RateLimited(30), ErrorMapper.fromResponse(429, "Too Many Requests", null))
    }

    @Test
    fun `5xx is server trouble even with an unreadable body`() {
        assertEquals(AppError.ServerTrouble(503), ErrorMapper.fromResponse(503, "<html>bad gateway</html>", null))
    }

    @Test
    fun `exceptions map by kind`() {
        assertEquals(AppError.Offline, ErrorMapper.fromException(IOException("no route")))
        assertTrue(ErrorMapper.fromException(SerializationException("bad")) is AppError.BadResponse)
        assertTrue(ErrorMapper.fromException(IllegalStateException("x")) is AppError.Unknown)
    }

    @Test
    fun `409 with unfinished blockers says how many`() {
        assertEquals(AppError.Blocked(1), map(409, "error_409_blocked_by_dependencies"))
    }

    @Test
    fun `409 cycle is its own error`() {
        assertEquals(AppError.Cycle, map(409, "error_409_cycle"))
    }

    @Test
    fun `409 already reviewed is its own error and a plain 409 stays a conflict`() {
        assertEquals(AppError.AlreadyReviewed, map(409, "error_409_already_reviewed"))
        assertTrue(map(409, "error_409_stale_edit") is AppError.Conflict)
    }

    @Test
    fun `an answer from the web framework still gives a readable reason`() {
        val framework = ErrorMapper.fromResponse(
            422,
            """{"detail":[{"loc":["body","title"],"msg":"Field required","type":"missing"}]}""",
            null
        )
        assertEquals(AppError.Validation(null, "Field required"), framework)
        val text = ErrorMapper.fromResponse(400, """{"detail":"Bad request body"}""", null)
        assertEquals(AppError.Validation(null, "Bad request body"), text)
    }

    @Test
    fun `an answer with only an error field still gives a readable refusal`() {
        val gate = ErrorMapper.fromResponse(403, """{"error":"This address is not allowed"}""", null)
        assertEquals(AppError.Refused("", "This address is not allowed"), gate)
    }

    @Test
    fun `an answer with no usable body gives an empty message the screen replaces with plain words`() {
        assertEquals(AppError.Refused("", ""), ErrorMapper.fromResponse(403, "", null))
        assertEquals(AppError.Validation(null, ""), ErrorMapper.fromResponse(422, "not json", null))
    }

    @Test
    fun `a normal coded answer is read exactly as before`() {
        val coded = ErrorMapper.fromResponse(403, """{"code":"nope","message":"Not for you","details":{}}""", null)
        assertEquals(AppError.Refused("nope", "Not for you"), coded)
    }

    @Test
    fun `400 read_only is an item that cannot be changed from here`() {
        assertEquals(AppError.ReadOnlyItem, map(400, "error_400_read_only_comment"))
    }
}
