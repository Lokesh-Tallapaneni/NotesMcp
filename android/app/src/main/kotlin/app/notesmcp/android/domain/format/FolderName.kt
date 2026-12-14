package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChatMember

/** The last part of an agent's folder ("TestC"), as the web's folderName() shows it; "" when there is none. */
fun folderName(path: String?): String = path.orEmpty().split('/', '\\').lastOrNull { it.isNotEmpty() }.orEmpty()

/** Each agent with a folder and that folder's whole path, for the chat's details: a phone has no tooltip. */
fun folderPaths(members: List<ChatMember>): List<Pair<String, String>> =
    members.mapNotNull { member -> member.workdir?.takeIf { it.isNotBlank() }?.let { member.name to it } }

/** The folders a chat's agents work in, each once and sorted ("builder, planner"), as the web's chat rows. */
fun chatFolders(members: List<ChatMember>): String =
    members.map { folderName(it.workdir) }.filter { it.isNotEmpty() }.distinct().sorted().joinToString(", ")
