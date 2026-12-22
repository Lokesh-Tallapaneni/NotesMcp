package app.notesmcp.android

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Files stay at or under [MAX_LINES] (CLAUDE.md section 3). detekt has no file-length rule, so this holds it: a new
 * file over the limit fails, and the files that were already over it when the rule was enforced are listed below.
 * Split one at a layout or responsibility boundary and take it off the list; never split just to hit the number.
 */
class FileSizeTest {
    private val root = File("src/main/kotlin/app/notesmcp/android")

    private fun linesOf(file: File): Int = file.readLines().size

    @Test
    fun `no file grows past the size limit unless it was already over it`() {
        val over = root.walkTopDown().filter { it.extension == "kt" && linesOf(it) > MAX_LINES }
            .map { it.relativeTo(root).invariantSeparatorsPath }.toSortedSet()
        assertEquals("new files over $MAX_LINES lines", emptySet<String>(), over - ALREADY_OVER)
    }

    @Test
    fun `a listed file that is back under the limit leaves the list`() {
        val back = ALREADY_OVER.filter { path -> File(root, path).let { !it.exists() || linesOf(it) <= MAX_LINES } }
        assertEquals("take these off ALREADY_OVER", emptyList<String>(), back)
    }

    private companion object {
        const val MAX_LINES = 300
        val ALREADY_OVER = setOf(
            "data/mapper/ReadMapper.kt",
            "data/outbox/OutboxProcessor.kt",
            "data/outbox/OutboxRepository.kt",
            "data/remote/NotesApi.kt",
            "data/remote/dto/ReadDtos.kt",
            "data/repository/ReadRepository.kt",
            "di/AppContainer.kt",
            "domain/format/Markdown.kt",
            "domain/model/ReadModels.kt",
            "ui/common/MarkdownView.kt",
            "ui/common/Rows.kt",
            "ui/designsystem/components/Controls.kt",
            "ui/designsystem/components/FlatListRow.kt",
            "ui/designsystem/components/NavBars.kt",
            "ui/designsystem/components/Navigation.kt",
            "ui/designsystem/components/Overlays.kt",
            "ui/feature/attachment/AttachmentScreen.kt",
            "ui/feature/connect/ConnectScreen.kt",
            "ui/feature/item/ItemScreen.kt",
            "ui/feature/lists/AgentChatParts.kt",
            "ui/feature/lists/AgentChatScreen.kt",
            "ui/feature/lists/AgentChatViewModel.kt",
            "ui/feature/lists/AgentChatsScreen.kt",
            "ui/feature/lists/AgentConversationsScreen.kt",
            "ui/feature/lists/AgentDirectory.kt",
            "ui/feature/projects/ProjectsScreen.kt",
            "ui/feature/quickadd/QuickAddViewModel.kt",
            "ui/feature/records/RecordFormScreen.kt",
            "ui/feature/records/RecordTableControls.kt",
            "ui/feature/records/RecordsScreens.kt",
            "ui/feature/search/SearchScreen.kt",
            "ui/feature/settings/SettingsScreen.kt",
            "ui/feature/tasks/BatchBar.kt",
            "ui/feature/tasks/TasksScreen.kt",
            "ui/navigation/AppRoot.kt",
            "ui/navigation/Screens.kt"
        )
    }
}
