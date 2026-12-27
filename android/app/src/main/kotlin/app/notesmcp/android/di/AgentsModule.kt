package app.notesmcp.android.di

import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.outbox.AgentPostQueue
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.repository.AgentRunsRepository
import app.notesmcp.android.data.repository.AgentSessionsRepository
import kotlinx.coroutines.CoroutineDispatcher

/** What the Agents screen reads: agents, groups and their chats, and the runs of automations that ask one. */
class AgentsModule(
    api: NotesApi,
    posts: AgentPostQueue,
    snapshots: SnapshotDao,
    clock: AppClock,
    work: CoroutineDispatcher
) {
    val sessions = AgentSessionsRepository(api.agents, posts, snapshots, ApiClient.defaultJson, clock, work)
    val runs = AgentRunsRepository(api.agentRuns, snapshots, ApiClient.defaultJson, clock, work)
}
