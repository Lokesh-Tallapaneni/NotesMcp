package app.notesmcp.android.di

import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.lock.BiometricGate
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.feature.attachment.AttachmentViewModel
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import app.notesmcp.android.ui.feature.item.ItemActionsViewModel
import app.notesmcp.android.ui.feature.lists.AgentChatViewModel
import app.notesmcp.android.ui.feature.lists.AnswerSaver
import app.notesmcp.android.ui.feature.lists.NoteSuggester
import app.notesmcp.android.ui.feature.lists.NoteSuggestion
import app.notesmcp.android.ui.feature.map.TreeViewModel
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.queue.QueueViewModel
import app.notesmcp.android.ui.feature.quickadd.QuickAddViewModel
import app.notesmcp.android.ui.feature.records.RecordBatchViewModel
import app.notesmcp.android.ui.feature.records.RecordBoardViewModel
import app.notesmcp.android.ui.feature.records.RecordCommentsViewModel
import app.notesmcp.android.ui.feature.records.RecordFormViewModel
import app.notesmcp.android.ui.feature.review.ReviewActionsViewModel
import app.notesmcp.android.ui.feature.search.SearchViewModel
import app.notesmcp.android.ui.feature.settings.LocalSettingsViewModel
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayViewModel
import java.time.ZoneId
import kotlinx.coroutines.flow.map

/** One factory per screen, so a screen's view model never reaches into the container itself. */
fun AccountContainer.connectFactory(initialAddress: String): ViewModelProvider.Factory = viewModelFactory {
    initializer { ConnectViewModel(sessionRepository, initialAddress) }
}

fun AccountContainer.todayFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { TodayViewModel(sync.today, sync.scheduler, clock) }
}

fun AccountContainer.tasksFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        TasksViewModel(
            sync.tasks,
            sync.scheduler,
            clock,
            serverTimezone = { sessionRepository.account.value?.serverTimezone },
            savedState = createSavedStateHandle(),
            myName = people.me().observe().map { it?.value.orEmpty() },
            work = dispatchers.default
        )
    }
}

fun AccountContainer.settingsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        SettingsViewModel(
            sessionRepository,
            signOut,
            deviceTimezone = { ZoneId.systemDefault().id },
            pendingCount = outbox.repository.openCount,
            online = connectivityMonitor.state.map { it == ConnectionState.ONLINE }
        )
    }
}

private const val DEFAULT_INTERVAL_MS = 300_000L

/** A factory for any read-only screen: the saved answer first, refreshed while visible. */
fun <D> AccountContainer.resourceFactory(
    resource: Resource<D>,
    intervalMs: Long = DEFAULT_INTERVAL_MS,
    followsItems: Boolean = true
): ViewModelProvider.Factory = viewModelFactory {
    initializer { ResourceViewModel(resource, sync.scheduler, clock, intervalMs, followsItems) }
}

fun AccountContainer.searchFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { SearchViewModel(searchRepository) }
}

/** Search as a screen: it also keeps recent searches on this phone. */
fun AccountContainer.searchScreenFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        SearchViewModel(
            searchRepository,
            settings.recentSearches,
            savedState = createSavedStateHandle(),
            saveRecent = settings::setRecentSearches
        )
    }
}

/** The viewer for one attachment: cached copy or download, previews read on the default dispatcher. */
fun AccountContainer.attachmentFactory(attachment: ItemAttachment): ViewModelProvider.Factory =
    viewModelFactory {
        initializer { AttachmentViewModel(attachment, attachmentFiles::get, dispatchers.default) }
    }

fun AccountContainer.recordFormFactory(
    projectId: String,
    typeName: String,
    recordId: String?
): ViewModelProvider.Factory =
    viewModelFactory {
        initializer {
            RecordFormViewModel(
                recordsModule.editor,
                projectId,
                typeName,
                recordId,
                ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone),
                createSavedStateHandle(),
                records::detail
            )
        }
    }

/** Picking a type's records and changing them together. */
fun AccountContainer.recordCommentsFactory(recordId: String): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        RecordCommentsViewModel(
            recordsModule.comments,
            recordId,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE }
        )
    }
}

fun AccountContainer.recordBoardFactory(projectId: String): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        RecordBoardViewModel(
            recordsModule.editor,
            projectId,
            ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone)
        )
    }
}

fun AccountContainer.recordBatchFactory(projectId: String, typeName: String): ViewModelProvider.Factory =
    viewModelFactory {
        initializer {
            RecordBatchViewModel(
                recordsModule.editor,
                projectId,
                typeName,
                ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone)
            )
        }
    }

/** One open chat with agents, kept current by the live stream. */
fun AccountContainer.agentChatFactory(chatId: String): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        AgentChatViewModel(
            agentSessions,
            live.events,
            chatId,
            saver = AnswerSaver(outbox.repository) { connectivity.state.value == ConnectionState.ONLINE },
            notes = NoteSuggester { text, limit ->
                searchRepository.savedTitles(text, limit).map { NoteSuggestion(it.title, it.isTask) }
            },
            runAgain = agentRuns::runAgain,
            savedState = createSavedStateHandle()
        )
    }
}

fun AccountContainer.queueFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { QueueViewModel(outbox.repository, discards) }
}

fun AccountContainer.quickAddFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        QuickAddViewModel(
            outbox = outbox.repository,
            clock = { serverClock() },
            savedState = createSavedStateHandle(),
            online = connectivity.state.map { it == ConnectionState.ONLINE }
        )
    }
}

fun AccountContainer.itemActionsFactory(itemId: String): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        val detail = readRepository.item(itemId)
        ItemActionsViewModel(
            itemId = itemId,
            editor = editing.items,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            pinned = detail.observe().map { it?.value?.pinned == true },
            source = detail.observe().map { it?.value?.source }
        )
    }
}

fun AccountContainer.reviewActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        ReviewActionsViewModel(
            reviewer = editing.reviewer,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            ownLabel = sessionRepository.account.map { it?.displayName }
        )
    }
}

fun AccountContainer.batchActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        BatchActionsViewModel(
            batch = editing.batch,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE }
        )
    }
}

fun AccountContainer.catalogActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        CatalogActionsViewModel(
            editor = editing.catalog,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            canAdmin = sessionRepository.account.map { it?.canAdmin == true }
        )
    }
}

fun AccountContainer.localSettingsFactory(context: android.content.Context): ViewModelProvider.Factory =
    viewModelFactory {
        initializer {
            LocalSettingsViewModel(
                settings = settings,
                appLock = phone.appLock,
                applyReminders = phone.reminderScheduler::apply,
                canAuthenticate = { BiometricGate.canAuthenticate(context) },
                appPin = phone.appPin
            )
        }
    }

/** The Tree a level at a time, from `/tree`. */
fun AccountContainer.treeFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { TreeViewModel(trees, clock) }
}
