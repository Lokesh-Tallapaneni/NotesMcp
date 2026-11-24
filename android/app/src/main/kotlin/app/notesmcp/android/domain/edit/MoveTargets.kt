package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.model.ProjectSummary

/** The projects an item can be moved to: every active one except where it already is. */
fun moveTargets(projects: List<ProjectSummary>, currentProjectId: String?): List<ProjectSummary> =
    projects.filter { !it.archived && it.id != currentProjectId }
