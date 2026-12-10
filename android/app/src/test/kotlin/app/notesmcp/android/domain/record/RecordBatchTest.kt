package app.notesmcp.android.domain.record

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordBatchTest {
    @Test
    fun `undoing a set field puts each record's own value back, one call per value`() {
        val result = RecordBatchResult(
            changed = mapOf(
                "r1" to mapOf("stage" to "Lead"),
                "r2" to mapOf("stage" to "Lead"),
                "r3" to mapOf("stage" to null)
            ),
            refused = emptyList()
        )
        val undo = RecordBatch.undo(RecordBatchAction.SetField("stage", "Won"), result)
        assertEquals(
            listOf(
                RecordBatchAction.SetField("stage", "Lead") to listOf("r1", "r2"),
                RecordBatchAction.SetField("stage", null) to listOf("r3")
            ),
            undo
        )
    }

    @Test
    fun `undoing an archive restores only the records that were not archived before`() {
        val result = RecordBatchResult(
            changed = mapOf("r1" to mapOf("archived" to false), "r2" to mapOf("archived" to true)),
            refused = listOf(RecordRefusal("r3", "in use"))
        )
        assertEquals(
            listOf(RecordBatchAction.Restore to listOf("r1")),
            RecordBatch.undo(RecordBatchAction.Archive, result)
        )
        assertEquals(3, result.matched)
    }

    @Test
    fun `a delete has nothing to undo`() {
        val result = RecordBatchResult(mapOf("r1" to emptyMap()), emptyList())
        assertTrue(RecordBatch.undo(RecordBatchAction.Delete, result).isEmpty())
    }
}
