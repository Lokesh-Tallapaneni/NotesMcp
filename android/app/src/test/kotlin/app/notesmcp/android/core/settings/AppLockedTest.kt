package app.notesmcp.android.core.settings

import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The app is locked when the person turned the lock on or when the signed-in key runs agents. Everything that hides
 * content behind the lock (the lock screen, FLAG_SECURE, the Today widget) reads both, through one helper.
 */
class AppLockedTest {
    @Test
    fun `either the chosen lock or a key that requires it locks the app`() = runTest {
        val enabled = MutableStateFlow(false)
        val required = MutableStateFlow(false)
        assertFalse(appLocked(enabled, required).first())
        required.value = true
        assertTrue(appLocked(enabled, required).first())
        required.value = false
        enabled.value = true
        assertTrue(appLocked(enabled, required).first())
    }

    @Test
    fun `nothing outside Settings reads the chosen lock alone`() {
        val allowed = setOf("AppSettings.kt", "LocalSettingsViewModel.kt")
        val alone = File("src/main/kotlin").walk()
            .filter { it.extension == "kt" && it.name !in allowed }
            .flatMap { file ->
                file.readLines().withIndex()
                    .filter { (_, line) -> "settings.lockEnabled" in line }
                    .map { (at, _) -> "${file.name}:${at + 1}" }
            }
            .toList()
        assertEquals(emptyList<String>(), alone)
    }
}
