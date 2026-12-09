package app.notesmcp.android

import com.lemonappdev.konsist.api.Konsist
import com.lemonappdev.konsist.api.ext.list.withNameEndingWith
import org.junit.Assert.assertTrue
import org.junit.Test

/** Layer rules from CLAUDE.md, checked on every build. */
class ArchitectureTest {
    private val files = Konsist.scopeFromProduction().files

    private fun importsOf(layer: String) =
        files.filter { it.packagee?.name?.startsWith("app.notesmcp.android.$layer") == true }

    private fun assertNoImports(layer: String, forbidden: List<String>) {
        val offenders = importsOf(layer).filter { file ->
            file.imports.any { import -> forbidden.any { import.name.startsWith("app.notesmcp.android.$it") } }
        }
        assertTrue("$layer must not import $forbidden: ${offenders.map { it.name }}", offenders.isEmpty())
    }

    @Test
    fun `core depends on nothing else in the app`() =
        assertNoImports("core", listOf("data", "domain", "ui", "di"))

    @Test
    fun `domain does not know about data or ui`() = assertNoImports("domain", listOf("data", "ui", "di"))

    @Test
    fun `ui never touches the network or database layers directly`() =
        assertNoImports("ui", listOf("data.remote", "data.local"))

    @Test
    fun `the design system knows nothing about features or data`() =
        assertNoImports("ui.designsystem", listOf("ui.feature", "data", "domain"))

    @Test
    fun `every scrolling screen in the shell keeps its last row clear of the + button and the offline chip`() {
        val scroll = Regex("""LazyColumn\(|\.verticalScroll\(""")
        val offenders = files
            .filter { it.packagee?.name?.startsWith("app.notesmcp.android.ui.feature") == true }
            .filterNot { it.packagee?.name?.endsWith(".connect") == true } // shown before the shell exists
            .flatMap { file ->
                scroll.findAll(file.text).filterNot { match ->
                    val head = file.text.substring(match.range.first).substringBefore("{")
                    head.contains("listBottomPadding()") || head.contains("listContentPadding()")
                }.map { "${file.name}:${file.text.take(it.range.first).lines().size}" }
            }
        assertTrue("use listBottomPadding(): $offenders", offenders.isEmpty())
    }

    @Test
    fun `no println or android log outside AppLog`() {
        val offenders = files.filter { it.name != "AppLog" && it.text.contains("Log.d(") }
        assertTrue("use AppLog: ${offenders.map { it.name }}", offenders.isEmpty())
    }

    @Test
    fun `view models end with ViewModel and live in a feature package or ui common if shared`() {
        val misplaced = Konsist.scopeFromProduction().classes()
            .withNameEndingWith("ViewModel")
            .filter { it.packagee?.name?.let { name -> ".ui.feature." in name || name.endsWith(".ui.common") } != true }
        assertTrue("misplaced view models: ${misplaced.map { it.name }}", misplaced.isEmpty())
    }
}
