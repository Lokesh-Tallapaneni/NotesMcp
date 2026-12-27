package app.notesmcp.android.di

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.data.repository.LocalDataWiper
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SignOutWipeTest {
    @Test
    fun signingOutForgetsWhatTheLastPersonSearchedFor() {
        val container = AppContainer(ApplicationProvider.getApplicationContext()).accounts.open.value
        container.settings.setRecentSearches(listOf("layoff plan"))
        container.settings.setRecentProjects(listOf("proj-1"))
        val wiper = AccountContainer::class.java.getDeclaredField("wiper").apply { isAccessible = true }
            .get(container) as LocalDataWiper
        runBlocking { wiper.wipe() }
        assertEquals(emptyList<String>(), container.settings.recentSearches.value)
        assertEquals(emptyList<String>(), container.settings.recentProjects.value)
    }
}
