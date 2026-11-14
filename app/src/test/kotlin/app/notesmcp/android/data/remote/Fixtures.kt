package app.notesmcp.android.data.remote

/** Loads a recorded server response from the shared fixtures folder (on the test classpath). */
object Fixtures {
    fun load(name: String): String {
        val stream = checkNotNull(Fixtures::class.java.getResourceAsStream("/$name.json")) { "missing fixture $name" }
        return stream.bufferedReader().use { it.readText() }
    }
}
