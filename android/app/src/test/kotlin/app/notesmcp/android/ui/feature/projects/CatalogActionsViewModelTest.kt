package app.notesmcp.android.ui.feature.projects

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.CatalogEditor
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.CatalogDone
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class CatalogActionsViewModelTest {
    private class FakeEditor(var result: AppResult<CatalogDone> = AppResult.Success(CatalogDone.DONE)) : CatalogEditor {
        val performed = mutableListOf<CatalogAction>()

        /** While set, an action waits for it: the model stays busy. */
        var gate: CompletableDeferred<Unit>? = null

        override suspend fun perform(action: CatalogAction): AppResult<CatalogDone> {
            performed += action
            gate?.await()
            return result
        }
    }

    private val editor = FakeEditor()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)
    private val admin = MutableStateFlow(false)

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun TestScope.model(): CatalogActionsViewModel {
        val model = CatalogActionsViewModel(editor, canWrite, online, admin)
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
        return model
    }

    @Test
    fun `an action runs and reports done`() = runTest {
        val model = model()
        val action = CatalogAction.ArchiveProject("p1")
        model.onEvent(CatalogEvent.Run(action))
        assertEquals(listOf<CatalogAction>(action), editor.performed)
        val notice = model.state.value.notice
        assertTrue(notice is CatalogNotice.Done && notice.action == action)
        assertFalse(model.state.value.busy)
    }

    @Test
    fun `offline and view only are told apart and nothing is sent`() = runTest {
        val model = model()
        online.value = false
        runCurrent()
        model.onEvent(CatalogEvent.Run(CatalogAction.DeleteTag("a")))
        assertEquals(true, (model.state.value.notice as CatalogNotice.Unavailable).offline)
        online.value = true
        canWrite.value = false
        runCurrent()
        model.onEvent(CatalogEvent.TappedUnavailable)
        assertEquals(false, (model.state.value.notice as CatalogNotice.Unavailable).offline)
        assertTrue(editor.performed.isEmpty())
    }

    @Test
    fun `a failure is shown and a dropped connection reads as needs a connection`() = runTest {
        val model = model()
        editor.result = AppResult.Failure(AppError.NotFound)
        model.onEvent(CatalogEvent.Run(CatalogAction.RenameTag("a", "b")))
        assertEquals(AppError.NotFound, (model.state.value.notice as CatalogNotice.Failed).error)
        editor.result = AppResult.Failure(AppError.Offline)
        model.onEvent(CatalogEvent.Run(CatalogAction.RenameTag("a", "b")))
        assertEquals(true, (model.state.value.notice as CatalogNotice.Unavailable).offline)
    }

    @Test
    fun `while an action runs a tap says to wait, never that the key can only view`() = runTest {
        admin.value = true
        val gate = CompletableDeferred<Unit>()
        editor.gate = gate
        val model = model()
        model.onEvent(CatalogEvent.Run(CatalogAction.RenameTag("a", "b")))
        assertTrue(model.state.value.busy)
        model.onEvent(CatalogEvent.TappedUnavailable)
        assertTrue(model.state.value.notice is CatalogNotice.Busy)
        model.onEvent(CatalogEvent.TappedAdminOnly)
        assertTrue(model.state.value.notice is CatalogNotice.Busy)
        model.onEvent(CatalogEvent.Run(CatalogAction.DeleteTag("c")))
        assertTrue(model.state.value.notice is CatalogNotice.Busy)
        gate.complete(Unit)
        runCurrent()
        assertEquals(listOf<CatalogAction>(CatalogAction.RenameTag("a", "b")), editor.performed)
        assertTrue(model.state.value.notice is CatalogNotice.Done)
    }

    @Test
    fun `available is false while busy offline or view only`() = runTest {
        val model = model()
        assertTrue(model.state.value.available)
        canWrite.value = false
        runCurrent()
        assertFalse(model.state.value.available)
    }

    @Test
    fun `admin controls are available only to an admin key that is online`() = runTest {
        val model = model()
        assertFalse(model.state.value.adminAvailable)
        admin.value = true
        runCurrent()
        assertTrue(model.state.value.adminAvailable)
        online.value = false
        runCurrent()
        assertFalse(model.state.value.adminAvailable)
    }

    @Test
    fun `tapping an admin control with a write key that is not admin says it needs admin`() = runTest {
        val model = model()
        model.onEvent(CatalogEvent.TappedAdminOnly)
        assertTrue(model.state.value.notice is CatalogNotice.NeedsAdmin)
        canWrite.value = false
        runCurrent()
        model.onEvent(CatalogEvent.TappedAdminOnly)
        assertTrue(model.state.value.notice is CatalogNotice.Unavailable)
    }

    @Test
    fun `a sync still running says so instead of done`() = runTest {
        admin.value = true
        editor.result = AppResult.Success(CatalogDone.STILL_RUNNING)
        val model = model()
        model.onEvent(CatalogEvent.Run(CatalogAction.SyncSource("github")))
        assertTrue((model.state.value.notice as CatalogNotice.Done).stillRunning)
    }

    @Test
    fun `a finished sync is plain done`() = runTest {
        admin.value = true
        val model = model()
        model.onEvent(CatalogEvent.Run(CatalogAction.SyncSource("github")))
        assertFalse((model.state.value.notice as CatalogNotice.Done).stillRunning)
    }
}
