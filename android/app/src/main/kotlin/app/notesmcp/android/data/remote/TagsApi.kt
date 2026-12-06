package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.MergeTagRequestDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TagNameRequestDto
import kotlinx.serialization.json.JsonElement

/** Renaming, merging and deleting tags. The routes take an id; the screens know tags by name. */
class TagsApi(private val client: ApiClient, private val tags: suspend () -> AppResult<TagListDto>) {
    suspend fun renameTag(name: String, newName: String): AppResult<Unit> = tagId(name).flatMap { id ->
        client.patch(
            Endpoints.tag(id),
            ApiClient.defaultJson.encodeToString(TagNameRequestDto.serializer(), TagNameRequestDto(newName)),
            JsonElement.serializer()
        ).map { }
    }

    /** Folds the tag [name] into the existing tag [into]; both are looked up by name. */
    suspend fun mergeTag(name: String, into: String): AppResult<Unit> = tagId(name).flatMap { id ->
        tagId(into).flatMap { intoId ->
            client.post(
                Endpoints.tagMerge(id),
                ApiClient.defaultJson.encodeToString(MergeTagRequestDto.serializer(), MergeTagRequestDto(intoId)),
                strategy = JsonElement.serializer()
            ).map { }
        }
    }

    suspend fun deleteTag(name: String): AppResult<Unit> = tagId(name).flatMap { id ->
        client.delete(Endpoints.tag(id), strategy = JsonElement.serializer()).map { }
    }

    private suspend fun tagId(name: String): AppResult<String> = tags().flatMap { list ->
        list.tags.firstOrNull { it.name.equals(name.trim().removePrefix("#"), ignoreCase = true) }
            ?.let { AppResult.Success(it.id) }
            ?: AppResult.Failure(AppError.NotFound)
    }
}
