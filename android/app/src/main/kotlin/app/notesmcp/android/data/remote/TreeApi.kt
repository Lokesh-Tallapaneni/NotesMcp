package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.TreePageDto

/** `GET /tree`: the tree one level at a time (round 4); an older server answers 404. */
class TreeApi(private val client: ApiClient) {
    /** Children of [parentId], or the top level: items with children, or with [loose] those without. */
    suspend fun level(parentId: String?, loose: Boolean, offset: Int): AppResult<TreePageDto> = client.get(
        Endpoints.TREE,
        buildMap {
            parentId?.let { put("parent_id", it) }
            if (loose) put("loose", "true")
            if (offset > 0) put("offset", offset.toString())
            put("limit", TREE_PAGE.toString())
        },
        TreePageDto.serializer()
    )

    companion object {
        const val TREE_PAGE = 200
    }
}
