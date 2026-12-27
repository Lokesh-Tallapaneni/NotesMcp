package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.result.meansStaleCopy
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.data.remote.dto.AgentChatUpdateRequestDto
import app.notesmcp.android.data.remote.dto.AgentGroupUpdateRequestDto
import app.notesmcp.android.data.remote.dto.SyncResultDto
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.edit.CatalogDone
import app.notesmcp.android.domain.edit.storedTagName
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.task.SavedViews

/** Renaming, archiving and merging projects and tags (spec section 8). Online only, write key required. */
interface CatalogEditor {
    suspend fun perform(action: CatalogAction): AppResult<CatalogDone>
}

class DefaultCatalogEditor(
    private val api: NotesApi,
    private val projects: ProjectsApi,
    private val canWrite: () -> Boolean,
    private val isOnline: () -> Boolean,
    private val afterWrite: suspend (CatalogAction) -> Unit,
    private val canAdmin: () -> Boolean = { false }
) : CatalogEditor {
    override suspend fun perform(action: CatalogAction): AppResult<CatalogDone> {
        val refusal = refusal(action) ?: invalid(action)
        if (refusal != null) return AppResult.Failure(refusal)
        val result = send(action)
        // A refusal changed nothing, but a stale one means the list here is out of date, so it is read again too.
        val error = result.errorOrNull()
        if (error == null || error.meansStaleCopy) afterWrite(action)
        return result
    }

    private fun refusal(action: CatalogAction): AppError? = when {
        !canWrite() -> AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)
        needsAdmin(action) && !canAdmin() -> AppError.NotAllowed(AppError.NotAllowed.Reason.ADMIN_REQUIRED)
        !isOnline() -> AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        else -> null
    }

    private fun needsAdmin(action: CatalogAction) =
        action is CatalogAction.SetRule ||
            action.touchesSource() ||
            action is CatalogAction.DeleteForever ||
            action is CatalogAction.EmptyArchive ||
            action is CatalogAction.RunAgent ||
            action.answersAgents() ||
            action is CatalogAction.ArchiveChat ||
            action is CatalogAction.RestoreChat ||
            action is CatalogAction.RestoreGroup

    /** What waits for the person on the Agents screen: held messages and runs of automations. */
    private fun CatalogAction.answersAgents() = when (this) {
        is CatalogAction.StartRun, is CatalogAction.SkipRun,
        is CatalogAction.SendHeld, is CatalogAction.DeclineHeld -> true
        else -> false
    }

    private fun CatalogAction.touchesSource() =
        this is CatalogAction.SyncSource || this is CatalogAction.DisconnectSource || this == CatalogAction.SyncAll

    private fun tooLong() = AppError.Validation("name", "at most ${ProjectTree.MAX_NAME} characters")

    private fun invalid(action: CatalogAction): AppError? = when {
        action is CatalogAction.CreateProject && action.name.isBlank() ->
            AppError.Validation("name", "must not be empty")
        action is CatalogAction.CreateProject && action.name.trim().length > ProjectTree.MAX_NAME -> tooLong()
        action is CatalogAction.RenameProject && action.name.trim().length > ProjectTree.MAX_NAME -> tooLong()
        action is CatalogAction.MoveProject && action.parentId == action.projectId ->
            AppError.Validation("parent_id", "a project cannot be its own parent")
        action is CatalogAction.CreateTag && action.name.removePrefix("#").isBlank() ->
            AppError.Validation("name", "must not be empty")
        action is CatalogAction.RenameProject && action.name.isBlank() ->
            AppError.Validation("name", "must not be empty")
        action is CatalogAction.RenameTag && action.newName.isBlank() ->
            AppError.Validation("name", "must not be empty")
        action is CatalogAction.MergeTag && action.into.isBlank() -> AppError.Validation("name", "must not be empty")
        action is CatalogAction.DeleteForever && action.ids.isEmpty() -> AppError.Validation("ids", "nothing selected")
        action is CatalogAction.SaveView && action.name.isBlank() -> AppError.Validation("name", "must not be empty")
        action is CatalogAction.RenameView && action.name.isBlank() -> AppError.Validation("name", "must not be empty")
        else -> null
    }

    private suspend fun send(action: CatalogAction): AppResult<CatalogDone> = when (action) {
        is CatalogAction.SyncSource -> api.syncSource(action.name).flatMap(::syncOutcome)
        is CatalogAction.DisconnectSource -> api.disconnectSource(action.name, action.purge).map {
            if (it.envOverrides.isEmpty()) CatalogDone.DONE else CatalogDone.STILL_CONNECTED
        }
        is CatalogAction.UnarchiveProject -> projects.unarchive(action.projectId).map {
            if (it.movedToRoot) CatalogDone.MOVED_TO_ROOT else CatalogDone.DONE
        }
        is CatalogAction.StartRun -> api.agentRuns.start(action.runId).map {
            if (it.run.status == "queued") CatalogDone.QUEUED else CatalogDone.DONE
        }
        else -> sendPlain(action).map { CatalogDone.DONE }
    }

    private suspend fun sendPlain(action: CatalogAction): AppResult<Unit> = when (action) {
        is CatalogAction.CreateProject ->
            api.createProject(action.name.trim(), action.idempotencyKey, action.parentId).map { }
        is CatalogAction.MoveProject -> projects.move(action.projectId, action.parentId)
        is CatalogAction.CreateTag -> api.createTag(storedTagName(action.name)).map { }
        is CatalogAction.RenameProject -> projects.rename(action.projectId, action.name.trim())
        is CatalogAction.SetProjectTarget -> projects.setTarget(action.projectId, action.target?.trim())
        is CatalogAction.ArchiveProject -> projects.archive(action.projectId)
        is CatalogAction.StarProject -> projects.star(action.projectId, action.starred)
        is CatalogAction.UnarchiveProject -> error("a restore is read by send")
        is CatalogAction.RenameTag -> api.tagEdits.renameTag(action.name, storedTagName(action.newName))
        is CatalogAction.MergeTag -> api.tagEdits.mergeTag(action.name, storedTagName(action.into))
        is CatalogAction.DeleteTag -> api.tagEdits.deleteTag(action.name)
        is CatalogAction.SaveView ->
            api.savedViewEdits.create(action.name.trim(), SavedViews.stateOf(action.query), action.idempotencyKey)
        is CatalogAction.RenameView -> api.savedViewEdits.rename(action.id, action.name.trim())
        is CatalogAction.DeleteView -> api.savedViewEdits.delete(action.id)
        is CatalogAction.SetRule -> api.agents.setRule(action.rule, action.enabled)
        is CatalogAction.SyncSource -> error("a source sync is read by syncOutcome")
        is CatalogAction.DisconnectSource -> error("a disconnect is read by send")
        CatalogAction.SyncAll -> api.syncAllSources()
        is CatalogAction.DeleteForever -> api.archive.deleteForGood(action.ids)
        is CatalogAction.EmptyArchive -> api.archive.empty()
        is CatalogAction.RunAgent -> api.agents.run(action.id, action.action)
        is CatalogAction.StartRun -> error("a start is read by send")
        is CatalogAction.SkipRun -> api.agentRuns.skip(action.runId)
        is CatalogAction.ArchiveChat -> api.agents.update(action.chatId, AgentChatUpdateRequestDto(archived = true))
        is CatalogAction.RestoreChat -> api.agents.update(action.chatId, AgentChatUpdateRequestDto(archived = false))
        is CatalogAction.RestoreGroup -> api.agents.updateGroup(
            action.groupId,
            AgentGroupUpdateRequestDto(archived = false)
        )
        is CatalogAction.SendHeld -> api.agents.approve(action.messageIds)
        is CatalogAction.DeclineHeld -> api.agents.decline(action.messageId, action.reason)
    }
}

/** The sync answered: `ok` and `partial` are done, `running` goes on in the background, anything else failed. */
internal fun syncOutcome(answer: SyncResultDto): AppResult<CatalogDone> = when (answer.outcome) {
    "ok", "partial" -> AppResult.Success(CatalogDone.DONE)
    "running" -> AppResult.Success(CatalogDone.STILL_RUNNING)
    else -> AppResult.Failure(AppError.SyncFailed(answer.outcome, answer.error))
}
