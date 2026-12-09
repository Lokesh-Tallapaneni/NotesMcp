package app.notesmcp.android.ui.common

import app.notesmcp.android.core.result.AppError
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RetryTest {
    @Test
    fun `a permission error offers no Try again`() {
        assertFalse(retryCanHelp(AppError.Forbidden("admin")))
        assertFalse(retryCanHelp(AppError.Unauthorized))
        assertFalse(retryCanHelp(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)))
    }

    @Test
    fun `a failure that can pass keeps Try again`() {
        assertTrue(retryCanHelp(AppError.Offline))
        assertTrue(retryCanHelp(AppError.ServerNotAnswering))
        assertTrue(retryCanHelp(AppError.ServerTrouble(503)))
        assertTrue(retryCanHelp(AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)))
    }
}
