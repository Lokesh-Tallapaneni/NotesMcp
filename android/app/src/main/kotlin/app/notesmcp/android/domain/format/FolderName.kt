package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatMember

/** The last part of an agent's folder ("TestC"), as the web's folderName() shows it; "" when there is none. */
fun folderName(path: String?): String = path.orEmpty().split('/', '\\').lastOrNull { it.isNotEmpty() }.orEmpty()

/** The last two parts of a folder ("…/work/api"), as the web's agent header and folder chips write it. */
fun shortFolder(path: String?): String {
    val parts = path.orEmpty().split('/', '\\').filter { it.isNotEmpty() }
    return if (parts.size > SHORT_PARTS) "…/" + parts.takeLast(SHORT_PARTS).joinToString("/") else path.orEmpty()
}

private const val SHORT_PARTS = 2

/** Each agent with a folder and that folder's whole path, for the chat's details: a phone has no tooltip. */
fun folderPaths(members: List<ChatMember>): List<Pair<String, String>> =
    members.mapNotNull { member -> member.workdir?.takeIf { it.isNotBlank() }?.let { member.name to it } }

/** The whole folders a chat's agents work in, each once and sorted, as the web's chat rows write them. */
fun chatFolders(members: List<ChatMember>): String =
    members.mapNotNull { it.workdir?.takeIf(String::isNotBlank) }.distinct().sorted().joinToString(", ")

/** How many of a chat's agents NotesMCP runs and how many of those run now; null when it runs none of them. */
fun runningCount(members: List<ChatMember>): Pair<Int, Int>? {
    val managed = members.filter { it.state != null }
    if (managed.isEmpty()) return null
    return managed.count { it.state == AgentState.IDLE || it.state == AgentState.WORKING } to managed.size
}
