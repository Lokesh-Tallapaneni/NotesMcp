package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test

/** Every code the server answers with (fixtures/error_codes.json, kept equal to the server) maps on purpose. */
class ErrorMapperCodesTest {
    @Test
    fun `no server error code falls through to a bare bad response`() {
        val text = checkNotNull(javaClass.classLoader?.getResource("error_codes.json")).readText()
        val codes = Json.parseToJsonElement(text).jsonObject.getValue("codes").jsonObject
        val unmapped = codes.mapNotNull { (code, status) ->
            val httpStatus = status.jsonPrimitive.int
            // Every 413 the server sends names its limit.
            val details = if (httpStatus == HTTP_TOO_LARGE) """{"limit_bytes":8388608}""" else "{}"
            val body = """{"code":"$code","message":"The server's words.","details":$details}"""
            val error = ErrorMapper.fromResponse(httpStatus, body, null)
            code.takeIf { error is AppError.BadResponse || error is AppError.Unknown }
        }
        assertEquals(emptyList<String>(), unmapped)
    }

    private companion object {
        const val HTTP_TOO_LARGE = 413
    }
}
