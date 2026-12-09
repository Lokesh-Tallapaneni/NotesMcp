package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.ProjectPeopleDto
import app.notesmcp.android.domain.model.Person
import app.notesmcp.android.domain.model.ProjectPeople

fun ProjectPeopleDto.toDomain(): ProjectPeople = ProjectPeople(
    people = items.map { Person(it.id, it.name.trim(), it.detail?.trim()?.ifBlank { null }) },
    canAssign = canAssign,
    canAdd = canAdd,
    note = note?.trim()?.ifBlank { null }
)
