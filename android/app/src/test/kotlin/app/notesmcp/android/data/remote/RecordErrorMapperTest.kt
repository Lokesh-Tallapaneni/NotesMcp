package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.RecordRuleError
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordErrorMapperTest {
    @Test
    fun `a rejected record write keeps every error the server listed`() {
        val body = """{"code":"record_invalid","message":"2 problems","details":{"errors":[
            {"path":"salary","rule":"minimum","expected":"1","received":"-5"},
            {"path":"status","rule":"one_of","expected":"one of","received":"x","options":["applied","offer"]}]}}"""
        val error = ErrorMapper.fromResponse(422, body, null)
        assertEquals(
            AppError.RecordRejected(
                listOf(
                    RecordRuleError("salary", "minimum", "1", "-5", emptyList()),
                    RecordRuleError("status", "one_of", "one of", "x", listOf("applied", "offer"))
                )
            ),
            error
        )
    }

    @Test
    fun `numbers and other values in an error arrive as text`() {
        val body = """{"code":"record_invalid","details":{"errors":[
            {"path":"salary","rule":"minimum","expected":1,"received":-5}]}}"""
        val error = ErrorMapper.fromResponse(422, body, null) as AppError.RecordRejected
        assertEquals("1", error.errors.single().expected)
        assertEquals("-5", error.errors.single().received)
    }

    @Test
    fun `a 422 without a record error list is still a plain validation error`() {
        val error = ErrorMapper.fromResponse(422, """{"code":"validation","message":"bad"}""", null)
        assertTrue(error is AppError.Validation)
    }
}
