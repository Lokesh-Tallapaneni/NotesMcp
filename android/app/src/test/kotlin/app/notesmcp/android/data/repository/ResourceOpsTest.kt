package app.notesmcp.android.data.repository

import app.notesmcp.android.FixedClock
import app.notesmcp.android.OFFLINE
import app.notesmcp.android.core.result.AppResult
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FakeResource<D>(initial: Cached<D>? = null) : Resource<D> {
    val data = MutableStateFlow(initial)
    var result: AppResult<Unit> = AppResult.Success(Unit)
    var refreshes = 0

    override fun observe(): Flow<Cached<D>?> = data

    override suspend fun refresh(): AppResult<Unit> {
        refreshes++
        return result
    }
}

class ResourceOpsTest {
    private val early = Instant.parse("2026-11-13T10:00:00Z")
    private val late = Instant.parse("2026-11-13T12:00:00Z")

    @Test
    fun `combineWith redraws when the flow changes and keeps the resource's age`() = runTest {
        val day = MutableStateFlow(1)
        val joined = FakeResource(Cached("tasks", early)).combineWith(day) { value, d -> "$value on $d" }
        assertEquals(Cached("tasks on 1", early), joined.observe().first())
        day.value = 2
        assertEquals(Cached("tasks on 2", early), joined.observe().first())
    }

    @Test
    fun `combineWith has no data before the resource does and refreshes the resource`() = runTest {
        val source = FakeResource<String>()
        val joined = source.combineWith(MutableStateFlow(1)) { value, d -> "$value$d" }
        assertNull(joined.observe().first())
        joined.refresh()
        assertEquals(1, source.refreshes)
    }

    @Test
    fun `mapValue transforms the value and keeps the time`() = runTest {
        val mapped = FakeResource(Cached(2, early)).mapValue { it * 10 }
        assertEquals(Cached(20, early), mapped.observe().first())
    }

    @Test
    fun `mapValue passes nothing through and delegates refresh`() = runTest {
        val source = FakeResource<Int>()
        val mapped = source.mapValue { it + 1 }
        assertNull(mapped.observe().first())
        source.result = OFFLINE
        assertEquals(OFFLINE, mapped.refresh())
        assertEquals(1, source.refreshes)
    }

    @Test
    fun `combined has no data until every part has some`() = runTest {
        val a = FakeResource(Cached("a", early))
        val b = FakeResource<Int>()
        val both = combineResources(a, b) { x, y -> "$x$y" }
        assertNull(both.observe().first())
        b.data.value = Cached(1, late)
        assertEquals(Cached("a1", early), both.observe().first())
    }

    @Test
    fun `combined age is that of the oldest part`() = runTest {
        val three = combineResources(
            FakeResource(Cached(1, late)),
            FakeResource(Cached(2, early)),
            FakeResource(Cached(3, late))
        ) { a, b, c -> a + b + c }
        assertEquals(Cached(6, early), three.observe().first())
    }

    @Test
    fun `combined refresh refreshes every part and reports the first failure`() = runTest {
        val a = FakeResource<Int>()
        val b = FakeResource<Int>().apply { result = OFFLINE }
        val c = FakeResource<Int>()
        val all = combineResources(a, b, c) { x, y, z -> x + y + z }
        assertEquals(OFFLINE, all.refresh())
        assertEquals(listOf(1, 1, 1), listOf(a.refreshes, b.refreshes, c.refreshes))
    }

    @Test
    fun `combined refresh succeeds when every part does`() = runTest {
        val ok = combineResources(FakeResource<Int>(), FakeResource<Int>()) { x, y -> x + y }
        assertEquals(AppResult.Success(Unit), ok.refresh())
    }

    @Test
    fun `refreshIfOlderThan skips a fresh answer and refreshes a stale or missing one`() = runTest {
        val clock = FixedClock(late)
        val fresh = FakeResource(Cached("p", late.minus(Duration.ofMinutes(4))))
        fresh.refreshIfOlderThan(Duration.ofMinutes(5), clock)
        assertEquals(0, fresh.refreshes)
        val stale = FakeResource(Cached("p", late.minus(Duration.ofMinutes(5))))
        stale.refreshIfOlderThan(Duration.ofMinutes(5), clock)
        assertEquals(1, stale.refreshes)
        val missing = FakeResource<String>()
        missing.refreshIfOlderThan(Duration.ofMinutes(5), clock)
        assertEquals(1, missing.refreshes)
    }
}
