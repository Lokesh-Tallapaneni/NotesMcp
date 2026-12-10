package app.notesmcp.android.core.settings

/** The look the app is drawn in, chosen once for the web and the phone (`/settings/appearance`). */
enum class Palette(val wire: String) {
    GRAPHITE("graphite"),
    PAPER("paper"),
    CONSOLE("console");

    companion object {
        val DEFAULT = GRAPHITE

        /** A palette a later server added (or nothing saved yet) draws in the default. */
        fun parse(wire: String?): Palette = entries.firstOrNull { it.wire == wire } ?: DEFAULT
    }
}
