package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.domain.format.savedAnswerBody
import app.notesmcp.android.domain.format.savedAnswerTitle
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace

/** Keeps an agent's answer as a note, or a task in the Inbox, through the outbox so it works offline. */
class AnswerSaver(private val outbox: OutboxRepository, private val online: () -> Boolean) {
    suspend fun save(post: ChatPost, asTask: Boolean): AppResult<AddedItem> {
        val title = savedAnswerTitle(post.body, post.author)
        val body = savedAnswerBody(post.body, post.author, post.createdAt)
        val offline = !online()
        val item = NewItem(title, body, asTask, null, null, emptyList(), null, null)
        return when (val result = outbox.createItem(item)) {
            is AppResult.Success -> {
                val place = AddedPlace.of(asTask, projectName = null, hasDue = false)
                AppResult.Success(AddedItem(result.value, title, place, offline))
            }
            is AppResult.Failure -> result
        }
    }
}
