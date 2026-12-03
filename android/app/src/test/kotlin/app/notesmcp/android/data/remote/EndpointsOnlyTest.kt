package app.notesmcp.android.data.remote

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

class EndpointsOnlyTest {
    private val prefix = "api" + "/v1"

    @Test
    fun `the api prefix is written only in the Endpoints files`() {
        val sources = File("src/main/kotlin").walkTopDown().filter { it.isFile && it.extension == "kt" }.toList()
        check(sources.isNotEmpty()) { "no sources found under ${File("src/main/kotlin").absolutePath}" }

        val offenders = sources
            .filterNot { it.name.startsWith("Endpoints") }
            .flatMap { file ->
                file.readLines().withIndex().filter { prefix in it.value }.map { "${file.name}:${it.index + 1}" }
            }

        assertEquals("server paths belong in Endpoints*.kt", emptyList<String>(), offenders)
    }

    @Test
    fun `the prefix is declared exactly once`() {
        val declarations = File("src/main/kotlin").walkTopDown()
            .filter { it.isFile && it.name.startsWith("Endpoints") }
            .sumOf { file -> file.readLines().count { prefix in it } }

        assertEquals(1, declarations)
    }
}
