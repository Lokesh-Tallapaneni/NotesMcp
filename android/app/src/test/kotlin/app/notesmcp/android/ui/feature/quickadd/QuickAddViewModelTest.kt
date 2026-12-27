package app.notesmcp.android.ui.feature.quickadd

import androidx.lifecycle.SavedStateHandle
import app.notesmcp.android.data.outbox.NoOutbox
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.ui.feature.item.ClockContext
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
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
    fun `a draft from another account brings its notes and does not wipe any here`() = runTest {
        val vm = viewModel()
        vm.onEvent(QuickAddEvent.Shared("Buy milk !high", "two litres"))
        assertEquals("Buy milk !high" to "two litres", vm.state.value.run { text to details })
        vm.onEvent(QuickAddEvent.Shared("and bread"))
        assertEquals("two litres", vm.state.value.details)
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
    fun opensAsATaskInTheProjectItWasOpenedFrom() = runTest {
        val model = viewModel()
        model.onEvent(QuickAddEvent.Opened(asTask = true, projectId = "p1"))
        runCurrent()
        assertTrue(model.state.value.isTask)
        assertEquals("p1", model.state.value.projectId)
    }

    @Test
    fun aProjectChosenInTheSheetSurvivesTheScreenBeingRebuilt() = runTest {
        val model = viewModel()
        model.onEvent(QuickAddEvent.Opened(asTask = true, projectId = "p1"))
        model.onEvent(QuickAddEvent.ProjectChosen("p2"))
        runCurrent()
        val rebuilt = viewModel()
        rebuilt.onEvent(QuickAddEvent.Opened(asTask = true, projectId = "p1"))
        runCurrent()
        assertEquals("p2", rebuilt.state.value.projectId)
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

    @Test
    fun `a picked day replaces the typed one and keeps the title`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Pay rent fri"))
        vm.onEvent(QuickAddEvent.SetDue("2026-11-26T00:00Z"))
        assertEquals(LocalDate.of(2026, 11, 26), vm.state.value.parsed.due)
        assertEquals("Pay rent", vm.state.value.parsed.title)
    }

    @Test
    fun `a picked day keeps its time and clearing it removes the typed words`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Call Sam tomorrow 4pm"))
        vm.onEvent(QuickAddEvent.SetDue("2026-11-27T09:30Z"))
        assertEquals(LocalDate.of(2026, 11, 27), vm.state.value.parsed.due)
        assertEquals(LocalTime.of(9, 30), vm.state.value.parsed.dueTime)
        vm.onEvent(QuickAddEvent.SetDue(null))
        assertEquals(null, vm.state.value.parsed.due)
        assertEquals("Call Sam", vm.state.value.parsed.title)
    }

    @Test
    fun `a picked priority replaces a typed one`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Ship it p1"))
        vm.onEvent(QuickAddEvent.SetPriority(Priority.LOW))
        assertEquals(Priority.LOW, vm.state.value.parsed.priority)
        assertEquals("Ship it", vm.state.value.parsed.title)
        vm.onEvent(QuickAddEvent.SetPriority(null))
        assertEquals(null, vm.state.value.parsed.priority)
    }

    @Test
    fun `a picked tag is added as a typed one would be`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Pay rent"))
        vm.onEvent(QuickAddEvent.AddTag("#big bills"))
        assertEquals(listOf("big-bills"), vm.state.value.parsed.tags)
        assertEquals("Pay rent", vm.state.value.parsed.title)
    }

    @Test
    fun `details are saved as the body`() = runTest {
        val outbox = NoOutbox()
        val vm = viewModel(SavedStateHandle(), outbox)
        vm.onEvent(QuickAddEvent.TextChanged("Trip plan"))
        vm.onEvent(QuickAddEvent.DetailsChanged("  Book the train  "))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertEquals("Book the train", outbox.created?.body)
    }

    @Test
    fun `add another saves and leaves an empty line for the next item`() = runTest {
        val outbox = NoOutbox()
        val vm = viewModel(SavedStateHandle(), outbox)
        vm.onEvent(QuickAddEvent.TypeChanged(false))
        vm.onEvent(QuickAddEvent.TextChanged("First #a"))
        vm.onEvent(QuickAddEvent.DetailsChanged("notes"))
        vm.onEvent(QuickAddEvent.SaveAndAddAnother)
        runCurrent()
        val state = vm.state.value
        assertEquals("First", outbox.created?.title)
        assertFalse(state.saved)
        assertEquals(listOf("", ""), listOf(state.text, state.details))
        assertFalse(state.isTask)
        assertEquals(1, state.addedCount)
        assertEquals("First", state.added?.title)
    }

    @Test
    fun `add closes the sheet and counts the item`() = runTest {
        val vm = viewModel(SavedStateHandle())
        vm.onEvent(QuickAddEvent.TextChanged("Only one"))
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertTrue(vm.state.value.saved)
        assertEquals(1, vm.state.value.addedCount)
    }

    @Test
    fun `tag suggestions match what is typed, most used first, without the ones already on the line`() {
        val known = listOf(TagSummary("bills", 3), TagSummary("big-bills", 9), TagSummary("calls", 20))
        assertEquals(listOf("big-bills", "bills"), tagSuggestions(known, "#Bi", taken = emptyList()))
        assertEquals(listOf("calls", "bills"), tagSuggestions(known, "", taken = listOf("big-bills")))
    }

    @Test
    fun `closing with words or notes typed keeps the draft, an empty or saved one does not`() = runTest {
        val vm = connected(true)
        runCurrent()
        assertFalse(vm.state.value.keepsDraft)
        vm.onEvent(QuickAddEvent.TextChanged("   "))
        assertFalse(vm.state.value.keepsDraft)
        vm.onEvent(QuickAddEvent.DetailsChanged("call before noon"))
        assertTrue(vm.state.value.keepsDraft)
        vm.onEvent(QuickAddEvent.DetailsChanged(""))
        vm.onEvent(QuickAddEvent.TextChanged("Call Sam"))
        assertTrue(vm.state.value.keepsDraft)
        vm.onEvent(QuickAddEvent.Save)
        runCurrent()
        assertFalse(vm.state.value.keepsDraft)
    }
}
