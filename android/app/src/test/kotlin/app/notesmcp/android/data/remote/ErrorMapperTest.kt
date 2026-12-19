package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import java.io.IOException
import java.io.InterruptedIOException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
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
    fun `404 is a missing item unless the server says the route is missing`() {
        assertEquals(AppError.NotFound, map(404, "error_404_item"))
        val route = """{"code":"route_not_found","message":"Not Found","details":{}}"""
        assertEquals(AppError.RouteMissing, ErrorMapper.fromResponse(404, route, null))
    }

    @Test
    fun `a 404 without one of our codes is a missing route, as from an older server or a proxy`() {
        assertEquals(AppError.RouteMissing, ErrorMapper.fromResponse(404, "", null))
        assertEquals(AppError.RouteMissing, ErrorMapper.fromResponse(404, "<html>Not Found</html>", null))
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
    fun `5xx keeps the server's own code and words`() {
        val body = """{"code":"credentials_locked","message":"There is no master key.","details":{}}"""
        assertEquals(
            AppError.ServerTrouble(503, "credentials_locked", "There is no master key."),
            ErrorMapper.fromResponse(503, body, null)
        )
    }

    @Test
    fun `a body over the server's limit is too large, naming the limit`() {
        val body = """{"code":"too_large","message":"too big","details":{"limit_bytes":8388608}}"""
        assertEquals(AppError.TooLarge(8_388_608), ErrorMapper.fromResponse(413, body, null))
        // A proxy's own 413 names no limit.
        assertTrue(ErrorMapper.fromResponse(413, "<html>too large</html>", null) is AppError.BadResponse)
    }

    @Test
    fun `a method the server does not take reads as a call this server lacks`() {
        val body = """{"code":"method_not_allowed","message":"Method Not Allowed","details":{}}"""
        assertEquals(AppError.RouteMissing, ErrorMapper.fromResponse(405, body, null))
    }

    @Test
    fun `exceptions map by kind`() {
        assertEquals(AppError.Offline, ErrorMapper.fromException(IOException("no route")))
        assertTrue(ErrorMapper.fromException(SerializationException("bad")) is AppError.BadResponse)
        assertTrue(ErrorMapper.fromException(IllegalStateException("x")) is AppError.Unknown)
    }

    @Test
    fun `a timeout is a server that did not answer, not an offline phone`() {
        assertEquals(AppError.ServerNotAnswering, ErrorMapper.fromException(SocketTimeoutException("timeout")))
        assertEquals(AppError.ServerNotAnswering, ErrorMapper.fromException(InterruptedIOException("timeout")))
        assertEquals(AppError.Offline, ErrorMapper.fromException(UnknownHostException("no such host")))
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
    fun `a framework 422 names the field in details like every other error`() {
        val body = """{"code":"validation","message":"title: Field required",""" +
            """"details":{"field":"title","reason":"Field required"}}"""
        assertEquals(AppError.Validation("title", "Field required"), ErrorMapper.fromResponse(422, body, null))
        val bad = """{"code":"bad_request","message":"Invalid JSON body","details":{}}"""
        assertEquals(AppError.Validation(null, "Invalid JSON body"), ErrorMapper.fromResponse(400, bad, null))
    }

    @Test
    fun `a framework 422 with a list of field errors is a validation error, not a record rejection`() {
        assertEquals(
            AppError.Validation("name", "Missing required parameter: name"),
            map(422, "error_422_framework_missing_field")
        )
    }

    @Test
    fun `a stale If-Match is a conflict`() {
        val body = """{"code":"precondition_failed","message":"item i1 changed since you read it","details":{}}"""
        assertEquals(AppError.Conflict("item i1 changed since you read it"), ErrorMapper.fromResponse(412, body, null))
    }

    @Test
    fun `an unconfigured source and an unsupported operation are refusals`() {
        val unconfigured = """{"code":"source_not_configured","message":"notion source not configured","details":{}}"""
        assertEquals(
            AppError.Refused("source_not_configured", "notion source not configured"),
            ErrorMapper.fromResponse(409, unconfigured, null)
        )
        val unsupported = """{"code":"attachments_unsupported","message":"local has no attachments","details":{}}"""
        assertEquals(
            AppError.Refused("attachments_unsupported", "local has no attachments"),
            ErrorMapper.fromResponse(501, unsupported, null)
        )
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
    fun `409 read_only is an item that cannot be changed from here`() {
        assertEquals(AppError.ReadOnlyItem, map(409, "error_409_read_only"))
    }
}
