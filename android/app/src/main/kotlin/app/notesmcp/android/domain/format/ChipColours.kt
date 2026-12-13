package app.notesmcp.android.domain.format

/** How many agent chip colours there are (ds.css --agent-1..6, AppColors agentChip). */
const val CHIP_COLOURS = 6

/**
 * Each agent's chip colour (1..6) in a chat whose members are [prefixes], in the chat's order. The colour comes from
 * the prefix, so an agent keeps it in every chat; one that would share an earlier member's colour takes the next
 * free one. The same rule as chipColours() in the web's static/agentchats.js.
 */
fun chipColours(prefixes: List<String>): Map<String, Int> {
    val used = BooleanArray(CHIP_COLOURS)
    val out = LinkedHashMap<String, Int>()
    for (prefix in prefixes) {
        var n = prefix.sumOf { it.code } % CHIP_COLOURS
        var tries = 0
        while (used[n] && tries < CHIP_COLOURS) {
            n = (n + 1) % CHIP_COLOURS
            tries++
        }
        used[n] = true
        out[prefix] = n + 1
    }
    return out
}
