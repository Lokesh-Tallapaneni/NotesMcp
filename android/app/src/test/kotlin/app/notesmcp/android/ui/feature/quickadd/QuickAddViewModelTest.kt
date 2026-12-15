package app.notesmcp.android.ui.feature.quickadd

import androidx.lifecycle.SavedStateHandle
import app.notesmcp.android.data.outbox.NoOutbox
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.ui.feature.item.ClockContext
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneOffset
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.StandardTestDispatcher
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
class QuickAddViewModelTest {
    private companion object {
        val NOON_UTC = ClockContext(Instant.parse("2026-11-24T12:00:00Z"), ZoneOffset.UTC)
    }

    private val saved = SavedStateHandle()

    private fun viewModel(handle: SavedStateHandle = saved, outbox: NoOutbox = NoOutbox()) =
        QuickAddViewModel(outbox, { NOON_UTC }, handle)

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `undoing a recognised time works whatever spacing the draft has`() = runTest {
        for (draft in listOf("Call at   4pm", "Call at\t4pm", "Call at 4pm")) {
            val vm = viewModel(SavedStateHandle())
            vm.onEvent(QuickAddEvent.TextChanged(draft))
            val chip = vm.state.value.parsed.recognised.single().text
            vm.onEvent(QuickAddEvent.Unrecognise(chip))
            assertEquals(draft, null, vm.state.value.parsed.dueTime)
            assertTrue(draft, vm.state.value.parsed.recognised.isEmpty())
        }
    }

    @Test
    fun `shared text fills an empty line`() = runTest {
        val vm = viewModel()
        vm.onEvent(QuickAddEvent.Shared("Read the RFC"))
        assertEquals("Read the RFC", vm.state.value.text)
    }

    @Test
    fun `a second share is added after the typed draft, not over it`() = runTest {
        val vm = viewModel()
        vm.onEvent(QuickAddEvent.TextChanged("Call the bank "))
        vm.onEvent(QuickAddEvent.Shared("https://example.com/statement"))
        assertEquals("Call the bank https://example.com/statement", vm.state.value.text)
    }

    @Test
    fun `an empty share leaves the draft alone`() = runTest {
        val vm = viewModel()
        vm.onEvent(QuickAddEvent.TextChanged("Draft"))
        vm.onEvent(QuickAddEvent.Shared(""))
        assertEquals("Draft", vm.state.value.text)
    }

    @Test
    fun `the draft survives the process being killed`() = runTest {
        val vm = viewModel()
        vm.onEvent(QuickAddEvent.TextChanged("Pay rent fri"))
        vm.onEvent(QuickAddEvent.TypeChanged(false))
        vm.onEvent(QuickAddEvent.ProjectChosen("p1"))
        runCurrent()
        val restored = viewModel(SavedStateHandle(saved.keys().associateWith { saved.get<Any>(it) }))
        assertEquals("Pay rent fri", restored.state.value.text)
        assertFalse(restored.state.value.isTask)
        assertEquals("p1", restored.state.value.projectId)
        assertEquals("Pay rent", restored.state.value.parsed.title)
    }

    @Test
    fun `a fresh sheet starts empty`() = runTest {
        val vm = viewModel(SavedStateHandle())
        assertEquals("", vm.state.value.text)
        assertEquals(true, vm.state.value.isTask)
    }

    private fun connected(up: Boolean) =
        QuickAddViewModel(NoOutbox(), { NOON_UTC }, SavedStateHandle(), flowOf(up))

    @Test
    fun `saving offline marks the item as not sent yet`() = runTest {
        val vm = connected(false)
        runCurrent()
        assertFalse(vm.state.value.online)
        vm.onEvent(QuickAddEvent.TextChanged("Call Sam"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertTrue(vm.state.value.saved)
        assertTrue(vm.state.value.savedOffline)
    }

    @Test
    fun `saving online is not marked as waiting`() = runTest {
        val vm = connected(true)
        runCurrent()
        vm.onEvent(QuickAddEvent.TextChanged("Call Sam"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertTrue(vm.state.value.saved)
        assertFalse(vm.state.value.savedOffline)
    }

    @Test
    fun `tomorrow is the server's tomorrow at midnight in the server's zone`() = runTest {
        // Server on UTC, phone in India: midnight on the phone was still "today" on the server (E-B7).
        val outbox = NoOutbox()
        val lateEvening = ClockContext(Instant.parse("2026-11-24T20:00:00Z"), ZoneOffset.UTC)
        val vm = QuickAddViewModel(outbox, { lateEvening }, SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Call Sam tomorrow"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertEquals(OffsetDateTime.parse("2026-11-25T00:00Z"), outbox.created?.due?.let(OffsetDateTime::parse))
    }

    @Test
    fun `a repeat phrase is sent with the task and only with a task`() = runTest {
        val outbox = NoOutbox()
        val vm = viewModel(SavedStateHandle(), outbox)
        vm.onEvent(QuickAddEvent.TextChanged("Pay rent every month"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertEquals("Pay rent", outbox.created?.title)
        assertEquals("every month", outbox.created?.repeat)

        val notes = NoOutbox()
        val note = viewModel(SavedStateHandle(), notes)
        note.onEvent(QuickAddEvent.TypeChanged(isTask = false))
        note.onEvent(QuickAddEvent.TextChanged("Pay rent every month"))
        note.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertEquals(null, notes.created?.repeat)
    }

    @Test
    fun `saving names what was added and where it went`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Buy milk"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertEquals(AddedItem("local:1", "Buy milk", AddedPlace.Inbox, offline = false), vm.state.value.added)
    }

    @Test
    fun `a dated task or a note is not called Inbox`() {
        assertEquals(AddedPlace.Elsewhere, AddedPlace.of(isTask = true, projectName = null, hasDue = true))
        assertEquals(AddedPlace.Notes, AddedPlace.of(isTask = false, projectName = null, hasDue = false))
        assertEquals(AddedPlace.InProject("Home"), AddedPlace.of(isTask = false, projectName = "Home", hasDue = false))
    }

    @Test
    fun opensAsANoteFromAScreenThatListsNotes() = runTest {
        val model = viewModel()
        model.onEvent(QuickAddEvent.Opened(asTask = false))
        runCurrent()
        assertFalse(model.state.value.isTask)
        assertEquals(false, model.state.value.openedAs)
        model.onEvent(QuickAddEvent.TextChanged("Trip ideas"))
        model.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertTrue(model.state.value.saved)
    }

    @Test
    fun aKindChosenInTheSheetSurvivesTheScreenBeingRebuilt() = runTest {
        val model = viewModel()
        model.onEvent(QuickAddEvent.Opened(asTask = false))
        model.onEvent(QuickAddEvent.TypeChanged(isTask = true))
        runCurrent()
        val rebuilt = viewModel()
        rebuilt.onEvent(QuickAddEvent.Opened(asTask = false))
        runCurrent()
        assertTrue(rebuilt.state.value.isTask)
        assertEquals(false, rebuilt.state.value.openedAs)
    }

    @Test
    fun openedWithoutAKindStaysATaskWithTheGeneralTitle() = runTest {
        val model = viewModel()
        model.onEvent(QuickAddEvent.Opened(asTask = null))
        runCurrent()
        assertTrue(model.state.value.isTask)
        assertEquals(null, model.state.value.openedAs)
    }
}
