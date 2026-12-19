package app.notesmcp.android.ui.common

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class DialogCallTest {
    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    @Test
    fun `a second tap while a create runs sends nothing, and the answer waits to be taken`() {
        val call = DialogCall<Unit, String>()
        val gate = CompletableDeferred<AppResult<String>>()
        var sent = 0
        call.submit {
            sent++
            gate.await()
        }
        call.submit {
            sent++
            gate.await()
        }
        assertTrue(call.saving)
        assertEquals(1, sent)
        gate.complete(AppResult.Success("a1"))
        assertFalse(call.saving)
        assertEquals("a1", call.takeDone())
        assertNull(call.takeDone())
    }

    @Test
    fun `a refusal is kept and cleared by the next try`() {
        val call = DialogCall<Unit, String>()
        call.submit { AppResult.Failure(AppError.Offline) }
        assertEquals(AppError.Offline, call.error)
        call.submit { AppResult.Success("a1") }
        assertNull(call.error)
    }

    @Test
    fun `the form is read once, however often the dialog asks`() {
        val call = DialogCall<String, Unit>()
        var reads = 0
        repeat(3) {
            call.load {
                reads++
                AppResult.Success("form")
            }
        }
        assertEquals(1, reads)
        assertEquals("form", call.form)
    }

    @Test
    fun `a form that could not be read is read again`() {
        val call = DialogCall<String, Unit>()
        call.load { AppResult.Failure(AppError.Offline) }
        assertEquals(AppError.Offline, call.error)
        call.load { AppResult.Success("form") }
        assertEquals("form", call.form)
        assertNull(call.error)
    }
}
