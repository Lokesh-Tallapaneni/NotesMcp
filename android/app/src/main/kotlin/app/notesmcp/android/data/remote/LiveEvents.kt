package app.notesmcp.android.data.remote

import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.data.mapper.toStep
import app.notesmcp.android.data.remote.dto.AgentChatStepDto
import app.notesmcp.android.domain.model.TurnStep
import java.io.IOException
import java.time.Duration
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.job
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okio.BufferedSource

/** What the server pushes that this app acts on. */
sealed interface LiveEvent {
    /** Something changed in a chat: a post, a status, its members or mode. */
    data class AgentChat(val chatId: String, val change: String) : LiveEvent

    /** More of the answer an agent is writing; [text] and [thinking] add to what came before, [steps] replace by id. */
    data class AgentProgress(
        val agentId: String,
        val turnId: String,
        val chatId: String,
        val text: String,
        val thinking: String,
        val steps: List<TurnStep>,
        val moreSteps: Int,
        val done: Boolean
    ) : LiveEvent

    data class AgentSession(val id: String, val state: String) : LiveEvent

    /** Events were missed and cannot be replayed: what the screens show should be read again. */
    data object Gap : LiveEvent
}

/** One frame of the stream: its id (asked for again after a drop), the event if this app reads it, or the hello. */
data class LiveFrame(val id: String?, val event: LiveEvent?, val connected: Boolean = false)

/** Why a stream ended: it dropped or the server closed it, the server refused it, or there is no server or key. */
enum class StreamEnd { DROPPED, REFUSED, NO_SERVER }

/** Opens the live stream once and reads it until it ends. */
fun interface LiveStream {
    suspend fun open(lastEventId: String?, onFrame: suspend (LiveFrame) -> Unit): StreamEnd
}

/** The server's event stream ([Endpoints.EVENTS]), read as text/event-stream with the key in the header. */
class LiveEvents(
    http: OkHttpClient,
    private val connection: Connection,
    private val io: CoroutineDispatcher,
    private val json: Json = ApiClient.defaultJson
) : LiveStream {
    // The server writes a keepalive every 30 s; a stream silent for longer than this has dropped.
    private val streaming = http.newBuilder().readTimeout(SILENCE).callTimeout(Duration.ZERO).build()

    override suspend fun open(lastEventId: String?, onFrame: suspend (LiveFrame) -> Unit): StreamEnd = withContext(io) {
        val base = connection.baseUrl()?.toHttpUrlOrNull()
        val key = connection.apiKey()
        if (base == null || key == null) return@withContext StreamEnd.NO_SERVER
        val request = Request.Builder()
            .url(base.newBuilder().addPathSegments(Endpoints.EVENTS).build())
            .header("Accept", "text/event-stream")
            .header("Authorization", "Bearer $key")
            .apply { lastEventId?.let { header("Last-Event-ID", it) } }
            .build()
        val call = streaming.newCall(request)
        // Reading blocks this thread, so leaving (the app went to the background) cancels the call itself.
        val cancelOnLeave = currentCoroutineContext().job.invokeOnCompletion { call.cancel() }
        try {
            call.execute().use { response ->
                if (!response.isSuccessful) return@withContext StreamEnd.REFUSED
                response.body?.source()?.let { readFrames(it, onFrame) }
            }
            StreamEnd.DROPPED
        } catch (e: IOException) {
            AppLog.warn("live stream dropped: ${e.javaClass.simpleName}")
            StreamEnd.DROPPED
        } finally {
            cancelOnLeave.dispose()
        }
    }

    private suspend fun readFrames(source: BufferedSource, onFrame: suspend (LiveFrame) -> Unit) {
        val frame = FrameLines()
        while (true) {
            val line = source.readUtf8Line() ?: return
            val (id, type, data) = frame.feed(line) ?: continue
            onFrame(frameOf(id, type, data))
        }
    }

    private fun frameOf(id: String?, type: String?, data: String): LiveFrame {
        if (type == "connected") return LiveFrame(null, null, connected = true)
        val event = try {
            eventOf(type, data)
        } catch (e: SerializationException) {
            AppLog.warn("live event $type could not be read: ${e.message}")
            null
        } catch (e: IllegalArgumentException) {
            AppLog.warn("live event $type could not be read: ${e.message}")
            null
        }
        return LiveFrame(id, event)
    }

    private fun eventOf(type: String?, data: String): LiveEvent? = when (type) {
        "agent_chat" -> json.decodeFromString(ChatEventDto.serializer(), data).let {
            LiveEvent.AgentChat(it.chat, it.change)
        }
        "agent_progress" -> json.decodeFromString(ProgressEventDto.serializer(), data).let {
            LiveEvent.AgentProgress(
                it.agent,
                it.turn,
                it.chat,
                it.text,
                it.thinking,
                it.steps.map { step -> step.toStep() },
                it.moreSteps,
                it.done
            )
        }
        "agent_session" -> json.decodeFromString(SessionEventDto.serializer(), data).let {
            LiveEvent.AgentSession(it.id, it.state)
        }
        // The server's word for "you missed more than it kept": everything is read again.
        "item_changed" -> LiveEvent.Gap.takeIf {
            json.decodeFromString(ChangeEventDto.serializer(), data).op == "resync"
        }
        else -> null
    }

    /** The lines of one event as they arrive: `id:`, `event:` and `data:` fields, comments skipped. */
    private class FrameLines {
        private var id: String? = null
        private var type: String? = null
        private val data = StringBuilder()

        /** Takes one line; a blank line finishes the event and returns it (id, type, data), else null. */
        fun feed(line: String): Triple<String?, String?, String>? {
            if (line.isEmpty()) return take()
            if (line.startsWith(":")) return null
            val value = line.substringAfter(':', "").removePrefix(" ")
            when (line.substringBefore(':')) {
                "id" -> id = value
                "event" -> type = value
                "data" -> data.append(if (data.isEmpty()) value else "\n$value")
            }
            return null
        }

        private fun take(): Triple<String?, String?, String>? {
            val done = Triple(id, type, data.toString()).takeIf { type != null || data.isNotEmpty() }
            id = null
            type = null
            data.clear()
            return done
        }
    }

    @Serializable
    private data class ChatEventDto(val chat: String, val change: String)

    @Serializable
    private data class ProgressEventDto(
        val agent: String,
        val turn: String,
        val chat: String,
        val text: String,
        val thinking: String,
        val steps: List<AgentChatStepDto>,
        @SerialName("more_steps") val moreSteps: Int,
        val done: Boolean
    )

    @Serializable
    private data class SessionEventDto(val id: String, val state: String)

    @Serializable
    private data class ChangeEventDto(val op: String? = null)

    private companion object {
        val SILENCE: Duration = Duration.ofSeconds(90)
    }
}
